"""How hard this computer is working, and the virtual machines and containers on it, for both Home
screens. Reads what the kernel publishes under /proc and /sys: nothing is asked of a virtual machine
or a container itself. Only the containers' names and health come from Docker. A Mac has neither
folder: there the CPU, memory, swap and uptime come from the system's own tools, and temperatures,
graphics cards, virtual machines and containers are not read. No GTK imports."""
import collections
import glob
import os
import re
import subprocess
import sys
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
# Docker does the same for each container.
MACHINES = '/sys/fs/cgroup/machine.slice/machine-qemu*.scope'
CONTAINERS = '/sys/fs/cgroup/system.slice/docker-*.scope'
BUSIEST = 4  # containers listed
MAC = sys.platform == 'darwin'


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
    if len(ticks) < 5:
        return 0, 0
    return sum(ticks) - ticks[3] - ticks[4], sum(ticks)  # idle, and waiting for a disk, is not work


def mac_cpu_times(host=[]):
    """The same on a Mac, asked of its kernel: ticks as user, system, idle and nice."""
    import ctypes
    try:
        system = ctypes.CDLL('/usr/lib/libSystem.B.dylib')
        host = host or host.append(system.mach_host_self()) or host
        ticks, count = (ctypes.c_uint * 4)(), ctypes.c_uint(4)
        if system.host_statistics(host[0], 3, ticks, ctypes.byref(count)):  # 3: HOST_CPU_LOAD_INFO
            return 0, 0
    except (OSError, AttributeError):
        return 0, 0
    return ticks[0] + ticks[1] + ticks[3], sum(ticks)


def run(*command):
    """What a command prints, '' when it cannot run."""
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ''


def mac_memory(vm_stat, size, swap):
    """The same names as /proc/meminfo gives, from a Mac's `vm_stat`, `sysctl -n hw.memsize` and
    `sysctl -n vm.swapusage`. Free for programs: pages nothing holds, and pages only kept in case."""
    page = int((re.search(r'page size of (\d+)', vm_stat) or [0, 4096])[1])
    pages = dict((name, int(count)) for name, count in re.findall(r'^(.+?):\s+(\d+)\.$', vm_stat, re.M))
    spare = sum(pages.get(f'Pages {kind}', 0) for kind in ('free', 'inactive', 'speculative'))
    megabytes = dict((name, float(count) * 2 ** 20) for name, count in re.findall(r'(total|free) = ([\d.]+)M', swap))
    return {'MemTotal': int(size.strip() or 0), 'MemAvailable': spare * page,
            'SwapTotal': megabytes.get('total', 0), 'SwapFree': megabytes.get('free', 0)}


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
    return {'name': name, 'percent': percent, 'figure': f'{percent}%', 'detail': detail, 'more': more,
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


def held(scope):
    """Bytes of this computer's memory a control group holds, leaving out files it merely has cached."""
    stat = dict(line.split() for line in text(f'{scope}/memory.stat').splitlines() if len(line.split()) == 2)
    return max(0, (number(f'{scope}/memory.current') or 0) - int(stat.get('inactive_file', 0)))


def machine_name(scope):
    r"""'web-box' from '…/machine-qemu\x2d1\x2dweb\x2dbox.scope': systemd spells '-' as \x2d."""
    plain = re.sub(r'\\x([0-9a-f]{2})', lambda m: chr(int(m[1], 16)), os.path.basename(scope))
    return re.sub(r'^machine-qemu-\d+-|\.scope$', '', plain)


class Monitor:
    """Reads the CPU every INTERVAL seconds and keeps the last two minutes of it."""

    def __init__(self):
        self.lock = threading.Lock()
        self.history = collections.deque(maxlen=HISTORY)
        self.last, self.at = None, 0
        self.groups = {}   # control group of a virtual machine or container: (CPU time used, when, rate)
        self.docker = {}   # container id: (name, status), as Docker tells it
        self.asked = None  # when Docker was last asked
        self.sample(0)
        time.sleep(0.05)  # long enough for a first reading, so there is one from the start
        self.sample(0)

    def sample(self, wait=INTERVAL - 0.2):
        """Safe to call often: it reads at most once per INTERVAL."""
        with self.lock:
            now = time.monotonic()
            if now - self.at < wait:
                return
            times = mac_cpu_times() if MAC else cpu_times(text('/proc/stat'))
            busy = share(self.last, times) if self.last else None
            if busy is not None:
                self.history.append(busy)
            self.last, self.at = times, now

            # What a virtual machine or a container does is the CPU time its control group used:
            # a rate of 1,000,000 microseconds a second is one core kept busy.
            groups = {}
            for scope in glob.glob(MACHINES) + glob.glob(CONTAINERS):
                used = first_number(f'{scope}/cpu.stat')
                if used is not None:
                    before = self.groups.get(scope)
                    groups[scope] = (used, now, (used - before[0]) / (now - before[1]) if before else 0)
            self.groups = groups

    def name_containers(self):
        """The kernel knows a container only by its long id: ask Docker for names and health, now and
        then, and sooner when a container has appeared that has no name yet."""
        ids = [os.path.basename(scope)[7:-6] for scope in self.groups if os.path.basename(scope).startswith('docker-')]
        every = 30 if all(cid in self.docker for cid in ids) else 4
        if not ids or (self.asked and time.monotonic() - self.asked < every):
            return
        self.asked = time.monotonic()
        try:
            listed = subprocess.run(['docker', 'ps', '--no-trunc', '--format', '{{.ID}}\t{{.Names}}\t{{.Status}}'],
                                    capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.TimeoutExpired):
            return
        docker = dict((line.split('\t')[0], line.split('\t')[1:]) for line in listed.splitlines()
                      if line.count('\t') == 2)
        with self.lock:
            self.docker = docker

    def watch(self, *also):
        """For a thread of its own: keeps the readings fresh, and whatever else is handed in."""
        while True:
            for job in (self.sample, self.name_containers) + also:
                job()
            time.sleep(INTERVAL)

    def snapshot(self):
        """What a Home screen draws: a line of words, the CPU's last two minutes, and the meters."""
        with self.lock:
            history, groups, docker = list(self.history), dict(self.groups), self.docker
        load = f'{os.getloadavg()[0]:.2f}'
        meters = [meter('CPU', history[-1] if history else 0, 100, degrees(cpu_temperature()),
                        f'{os.cpu_count()} threads · load {load} over the last minute')]
        meters += gpus()
        if MAC:
            mem = mac_memory(run('vm_stat'), run('sysctl', '-n', 'hw.memsize'), run('sysctl', '-n', 'vm.swapusage'))
        else:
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
        if MAC:
            booted = re.search(r'sec = (\d+)', run('sysctl', '-n', 'kern.boottime'))
            up = claude.ago(int(booted[1])) if booted else ''
        else:
            up = claude.ago(time.time() - float((text('/proc/uptime') or '0').split()[0]))
        if up:
            words.append('just started' if up == 'just now' else f'up {up}')

        # One row per virtual machine: how busy its own cores are, and how much of this computer's
        # memory it holds. What is free inside it, only the machine itself knows.
        machines = []
        for scope in sorted((g for g in groups if os.path.basename(g).startswith('machine-')), key=machine_name):
            cores = len(glob.glob(glob.escape(scope) + '/libvirt/vcpu*')) or 1
            plural = '' if cores == 1 else 's'
            memory_held = gb(held(scope))
            machines.append(meter(
                machine_name(scope), groups[scope][2], 1e6 * cores, f'{cores} core{plural} · {memory_held} GB',
                f'A virtual machine on this computer: how busy its {cores} processor core{plural} are. '
                f"It holds {memory_held} GB of this computer's memory.", 'CPU'))
        return {'summary': ' · '.join(words), 'history': history, 'meters': meters, 'machines': machines,
                'containers': containers(groups, docker)}


def containers(groups, docker):
    """The Docker containers: how many run and the memory they hold together, which are in trouble,
    and the few working hardest (their share of the whole computer's CPU; among equals, the ones
    holding the most memory). None when there are none."""
    found = [(round(rate / (os.cpu_count() or 1) / 10000), held(scope), os.path.basename(scope)[7:-6])
             for scope, (_used, _at, rate) in groups.items() if os.path.basename(scope).startswith('docker-')]
    if not found:
        return None
    trouble = [{'name': name, 'status': status} for name, status in docker.values()
               if 'unhealthy' in status or not status.startswith('Up') or 'Paused' in status]
    rows = [meter((docker.get(cid) or [cid[:12]])[0], busy, 100, f'{gb(memory_held)} GB',
                  f"A container: its share of this computer's processor. It holds {gb(memory_held)} GB of memory.",
                  'CPU')
            for busy, memory_held, cid in sorted(found, reverse=True)[:BUSIEST]]
    words = [f'{len(found)} running', f'holding {gb(sum(f[1] for f in found))} GB']
    return {'summary': ' · '.join(words + ([f'{len(trouble)} in trouble'] if trouble else [])),
            'trouble': trouble, 'busiest': rows}
