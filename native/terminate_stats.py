"""How hard this computer is working, and the virtual machines on it, for both Home screens. Reads
only what the kernel publishes under /proc and /sys: nothing is asked of a virtual machine itself.
No GTK imports."""
import collections
import glob
import os
import re
import threading
import time

import terminate_claude as claude

INTERVAL = 2  # seconds between CPU readings
HISTORY = 60  # readings kept: two minutes. Keep in step with SPARK in web/app.js.
# Where a meter turns amber ('high'), then red ('full'). Swap stops at amber: full swap only hurts
# once memory is full too, and then Memory says so.
LIMITS = {'CPU': (75, 90), 'GPU': (75, 90), 'Memory': (80, 92), 'Swap': (90, 101), 'Disk': (85, 95)}
WORDS = ((10, 'Quiet'), (35, 'Light work'), (70, 'Busy'), (90, 'Working hard'), (101, 'Flat out'))
CPU_SENSORS = ('k10temp', 'zenpower', 'coretemp')
# libvirt keeps each running virtual machine in a control group of its own, which says what it uses.
MACHINES = '/sys/fs/cgroup/machine.slice/machine-qemu*.scope'


def text(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ''


def number(path):
    try:
        return int(text(path))
    except ValueError:
        return None


def first_number(path):
    """The number on the first line of a control group's file, such as cpu.stat ('usage_usec 123')."""
    try:
        return int(text(path).split()[1])
    except (IndexError, ValueError):
        return None


def cpu_times(stat):
    """(working, all) ticks since boot, from the first line of /proc/stat."""
    ticks = [int(n) for n in stat.split('\n', 1)[0].split()[1:9]]  # guest time is already in user
    return sum(ticks) - ticks[3] - ticks[4], sum(ticks)  # idle, and waiting for a disk, is not work


def share(before, after):
    """Percent of the time between two readings that was spent working, None if no time passed."""
    return round(100 * (after[0] - before[0]) / (after[1] - before[1])) if after[1] > before[1] else None


def memory(meminfo):
    """{'MemTotal': bytes, …} from /proc/meminfo."""
    found = {}
    for line in meminfo.splitlines():
        name, _, rest = line.partition(':')
        if rest.split():
            found[name] = int(rest.split()[0]) * 1024
    return found


def gb(size):
    return f'{size / 2 ** 30:.1f}' if size < 100 * 2 ** 30 else f'{size / 2 ** 30:.0f}'


def degrees(milli):
    return f'{round(milli / 1000)} °C' if milli else ''


def level(kind, percent):
    high, full = LIMITS[kind]
    return 'full' if percent >= full else 'high' if percent >= high else ''


def meter(name, part, whole, detail, more='', kind=None):
    """One row: how much of a whole is in use, a few words beside it, and more for whoever points.
    Its kind (its name, unless given) decides where it turns amber and red."""
    percent = min(100, max(0, round(100 * part / whole))) if whole else 0
    return {'name': name, 'percent': percent, 'detail': detail, 'more': more,
            'level': level(kind or name, percent)}


def cpu_temperature():
    for name in glob.glob('/sys/class/hwmon/hwmon*/name'):
        if text(name) in CPU_SENSORS:
            return number(os.path.join(os.path.dirname(name), 'temp1_input'))
    return None


def gpus():
    """A meter for each graphics card whose driver says how busy it is (amdgpu does)."""
    found = []
    for path in sorted(glob.glob('/sys/class/drm/card[0-9]*/device/gpu_busy_percent')):
        busy, device = number(path), os.path.dirname(path)
        if busy is None:
            continue
        hot = [number(p) for p in glob.glob(f'{device}/hwmon/hwmon*/temp1_input')]
        used, total = number(f'{device}/mem_info_vram_used'), number(f'{device}/mem_info_vram_total')
        more = f'Graphics memory: {gb(used or 0)} of {gb(total)} GB in use' if total else ''
        found.append(meter(f'GPU {len(found) + 1}' if found else 'GPU', busy, 100,
                           degrees(hot[0]) if hot else '', more, 'GPU'))
    return found


def machine_name(scope):
    r"""'os-staging' from '…/machine-qemu\x2d1\x2dos\x2dstaging.scope': systemd spells '-' as \x2d."""
    plain = re.sub(r'\\x([0-9a-f]{2})', lambda m: chr(int(m[1], 16)), os.path.basename(scope))
    return re.sub(r'^machine-qemu-\d+-|\.scope$', '', plain)


class Monitor:
    """Reads the CPU every INTERVAL seconds and keeps the last two minutes of it."""

    def __init__(self):
        self.lock = threading.Lock()
        self.history = collections.deque(maxlen=HISTORY)
        self.last, self.at = None, 0
        self.machines = {}  # control group of a virtual machine: (CPU time used, when, percent, cores)
        self.sample(0)
        time.sleep(0.05)  # long enough for a first reading, so there is one from the start
        self.sample(0)

    def sample(self, wait=INTERVAL - 0.2):
        """Safe to call often: it reads at most once per INTERVAL."""
        with self.lock:
            now = time.monotonic()
            if now - self.at < wait:
                return
            times = cpu_times(text('/proc/stat'))
            busy = share(self.last, times) if self.last else None
            if busy is not None:
                self.history.append(busy)
            self.last, self.at = times, now

            # A virtual machine's work is the CPU time its control group used, against its own cores.
            machines = {}
            for scope in glob.glob(MACHINES):
                used = first_number(f'{scope}/cpu.stat')  # microseconds
                if used is None:
                    continue
                cores = len(glob.glob(glob.escape(scope) + '/libvirt/vcpu*')) or 1
                before = self.machines.get(scope)
                busy = (used - before[0]) / ((now - before[1]) * 10000 * cores) if before else 0
                machines[scope] = (used, now, busy, cores)
            self.machines = machines

    def watch(self):
        """For a thread of its own, where nothing else keeps time."""
        while True:
            self.sample()
            time.sleep(INTERVAL)

    def snapshot(self):
        """What a Home screen draws: a line of words, the CPU's last two minutes, and the meters."""
        with self.lock:
            history, running = list(self.history), dict(self.machines)
        load = text('/proc/loadavg').split()[0]
        meters = [meter('CPU', history[-1] if history else 0, 100, degrees(cpu_temperature()),
                        f'{os.cpu_count()} threads · load {load} over the last minute')]
        meters += gpus()
        mem = memory(text('/proc/meminfo'))
        total, free = mem.get('MemTotal', 0), mem.get('MemAvailable', 0)
        meters.append(meter('Memory', total - free, total, f'{gb(total - free)} of {gb(total)} GB',
                            f'{gb(free)} GB is free for programs to use'))
        swap, left = mem.get('SwapTotal', 0), mem.get('SwapFree', 0)
        if swap:
            meters.append(meter('Swap', swap - left, swap, f'{gb(swap - left)} of {gb(swap)} GB',
                                'Memory that was set aside on the disk to make room'))
        disk = os.statvfs('/')
        used, free = (disk.f_blocks - disk.f_bfree) * disk.f_frsize, disk.f_bavail * disk.f_frsize
        meters.append(meter('Disk', used, used + free, f'{gb(free)} GB free',
                            f'{gb(used)} of {gb(used + free)} GB used on the system disk'))

        # The headline: the last ten seconds of CPU, or a graphics card if one is working harder.
        recent = history[-5:] or [0]
        hardest = max([sum(recent) / len(recent)] + [m['percent'] for m in meters if m['name'].startswith('GPU')])
        words = [next(word for limit, word in WORDS if hardest < limit)]
        words += [f"{m['name'].lower()} nearly full" for m in meters
                  if m['level'] == 'full' and m['name'] in ('Memory', 'Disk')]
        up = claude.ago(time.time() - float((text('/proc/uptime') or '0').split()[0]))
        words.append('just started' if up == 'just now' else f'up {up}')

        # One row per virtual machine: how busy its own cores are, and how much of this computer's
        # memory it holds. What is free inside it, only the machine itself knows.
        machines = []
        for scope in sorted(running, key=machine_name):
            _used, _at, busy, cores = running[scope]
            held = gb(first_number(f'{scope}/memory.stat') or 0)
            machines.append(meter(
                machine_name(scope), busy, 100, f"{cores} core{'' if cores == 1 else 's'} · {held} GB",
                f"A virtual machine on this computer: how busy its {cores} processor core"
                f"{'' if cores == 1 else 's'} are. It holds {held} GB of this computer's memory.", 'CPU'))
        return {'summary': ' · '.join(words), 'history': history, 'meters': meters, 'machines': machines}
