"""The computer's readings on Home. Run: python3 -m unittest -v test_terminate_stats."""
import os
import tempfile
import unittest

import terminate_stats as stats


class ReadingTest(unittest.TestCase):
    def test_idle_and_waiting_for_a_disk_are_not_work(self):
        before = stats.cpu_times('cpu  100 5 50 800 40 0 5 0 30 0\ncpu0 9 9 9 9 9 9 9 9 9 9')
        after = stats.cpu_times('cpu  150 5 100 850 40 0 5 0 60 0\n')
        self.assertEqual(before, (160, 1000))  # guest time is already counted in user
        self.assertEqual(stats.share(before, after), 67)
        self.assertIsNone(stats.share(after, after))  # no time has passed

    def test_memory_is_read_in_bytes(self):
        found = stats.memory('MemTotal:       62332448 kB\nMemAvailable:   20484084 kB\nHugePages_Total:       0\n')
        self.assertEqual(found['MemTotal'], 62332448 * 1024)
        self.assertEqual(stats.gb(found['MemTotal']), '59.4')
        self.assertEqual(stats.gb(227 * 2 ** 30), '227')

    def test_a_meter_turns_amber_then_red(self):
        self.assertEqual([stats.level('CPU', p) for p in (74, 75, 89, 90)], ['', 'high', 'high', 'full'])
        self.assertEqual([stats.level('Memory', p) for p in (79, 80, 92)], ['', 'high', 'full'])
        self.assertEqual(stats.level('Swap', 100), 'high')  # full swap alone is not an emergency
        self.assertEqual(stats.meter('Disk', 96, 100, '')['level'], 'full')
        self.assertEqual(stats.meter('GPU 2', 950, 1000, '', kind='GPU')['percent'], 95)
        self.assertEqual(stats.meter('Swap', 0, 0, '')['percent'], 0)

    def test_a_virtual_machine_is_named_as_libvirt_named_it(self):
        scope = r'/sys/fs/cgroup/machine.slice/machine-qemu\x2d1\x2dweb\x2dbox.scope'
        self.assertEqual(stats.machine_name(scope), 'web-box')
        self.assertEqual(stats.machine_name(r'machine-qemu\x2d12\x2dwin11.scope'), 'win11')


class MonitorTest(unittest.TestCase):
    def test_this_computer_reads_sensibly(self):
        monitor = stats.Monitor()
        facts = monitor.snapshot()
        names = [m['name'] for m in facts['meters']]
        self.assertEqual(names[0], 'CPU')
        self.assertLess(names.index('Memory'), names.index('Disk'))
        for m in facts['meters'] + facts['machines']:
            self.assertTrue(0 <= m['percent'] <= 100, m)
            self.assertIn(m['level'], ('', 'high', 'full'))
        memory = facts['meters'][names.index('Memory')]
        self.assertRegex(memory['detail'], r'^[\d.]+ of [\d.]+ GB$')
        self.assertGreater(memory['percent'], 0)
        self.assertEqual(len(facts['history']), 1)  # a first reading from the start
        self.assertRegex(facts['summary'], r'^(Quiet|Light work|Busy|Working hard|Flat out) · ')

    def test_it_reads_at_most_once_per_interval(self):
        monitor = stats.Monitor()
        monitor.sample()
        self.assertEqual(len(monitor.history), 1)
        monitor.sample(0)
        self.assertEqual(len(monitor.history), 2)

    def group(self, home, name, used, held, cached=0):
        """A control group as the kernel shows one: its CPU time so far and the memory it holds."""
        scope = os.path.join(home, name)
        os.makedirs(scope, exist_ok=True)
        with open(os.path.join(scope, 'cpu.stat'), 'w') as f:
            f.write(f'usage_usec {used}\nuser_usec 1\n')
        with open(os.path.join(scope, 'memory.current'), 'w') as f:
            f.write(f'{held + cached}\n')
        with open(os.path.join(scope, 'memory.stat'), 'w') as f:
            f.write(f'anon {held}\ninactive_file {cached}\n')
        return scope

    def pretend(self, home):
        real = stats.MACHINES, stats.CONTAINERS
        stats.MACHINES = os.path.join(home, 'machine-qemu*.scope')
        stats.CONTAINERS = os.path.join(home, 'docker-*.scope')
        self.addCleanup(lambda: setattr(stats, 'MACHINES', real[0]) or setattr(stats, 'CONTAINERS', real[1]))

    def test_a_virtual_machine_is_measured_against_its_own_cores(self):
        home = tempfile.mkdtemp(prefix='terminate-test-')
        name = r'machine-qemu\x2d3\x2dbuild\x2dbox.scope'
        scope = self.group(home, name, 5_000_000, 3 * 2 ** 30, cached=2 ** 30)
        for core in ('vcpu0', 'vcpu1'):
            os.makedirs(os.path.join(scope, 'libvirt', core))
        self.pretend(home)
        monitor = stats.Monitor()
        facts = monitor.snapshot()
        machine, = facts['machines']
        self.assertEqual((machine['name'], machine['percent'], machine['figure'], machine['detail']),
                         ('build-box', 0, '0%', '2 cores · 3.0 GB'))  # nothing used since the last reading
        self.assertIsNone(facts['containers'])
        self.group(home, name, 65_000_000, 3 * 2 ** 30)  # a minute of CPU time in an instant
        monitor.sample(0)
        self.assertEqual(monitor.snapshot()['machines'][0]['percent'], 100)  # more than two cores can do
        os.remove(os.path.join(scope, 'cpu.stat'))  # it was shut down
        monitor.sample(0)
        self.assertEqual(monitor.snapshot()['machines'], [])

    def test_containers_are_counted_named_and_the_troubled_ones_listed(self):
        home = tempfile.mkdtemp(prefix='terminate-test-')
        ids = ['a' * 64, 'b' * 64, 'c' * 64]
        for cid, held in zip(ids, (2 ** 30, 3 * 2 ** 30, 2 ** 29)):
            self.group(home, f'docker-{cid}.scope', 1_000_000, held)
        self.pretend(home)
        monitor = stats.Monitor()
        monitor.docker = {ids[0]: ['web', 'Up 2 hours (healthy)'], ids[1]: ['db', 'Up 2 hours (unhealthy)']}
        self.group(home, f'docker-{ids[2]}.scope', 500_000_000, 2 ** 29)  # this one has been hard at work
        monitor.sample(0)
        found = monitor.snapshot()['containers']
        self.assertEqual(found['summary'], '3 running · holding 4.5 GB · 1 in trouble')
        self.assertEqual(found['trouble'], [{'name': 'db', 'status': 'Up 2 hours (unhealthy)'}])
        # The busiest first, known by its short id until Docker has named it; then the largest.
        self.assertEqual([(m['name'], m['detail']) for m in found['busiest']],
                         [('c' * 12, '0.5 GB'), ('db', '3.0 GB'), ('web', '1.0 GB')])
        self.assertGreater(found['busiest'][0]['percent'], 0)



class MacTest(unittest.TestCase):
    def test_memory_from_a_mac(self):
        vm_stat = ('Mach Virtual Memory Statistics: (page size of 16384 bytes)\n'
                   'Pages free:                                     6022.\n'
                   'Pages active:                                 102894.\n'
                   'Pages inactive:                               101356.\n'
                   'Pages speculative:                               691.\n'
                   '"Translation faults":                      959420302.\n')
        mem = stats.mac_memory(vm_stat, '8589934592\n', 'total = 3072.00M  used = 1503.69M  free = 1568.31M  (encrypted)')
        self.assertEqual(mem['MemTotal'], 8 * 2 ** 30)
        self.assertEqual(mem['MemAvailable'], (6022 + 101356 + 691) * 16384)
        self.assertEqual(mem['SwapTotal'], 3072 * 2 ** 20)
        self.assertEqual(round(mem['SwapFree'] / 2 ** 20, 2), 1568.31)

    def test_nothing_to_read_is_not_a_crash(self):
        self.assertEqual(stats.cpu_times(''), (0, 0))
        self.assertEqual(stats.mac_memory('', '', '')['MemTotal'], 0)


if __name__ == '__main__':
    unittest.main()
