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
        scope = r'/sys/fs/cgroup/machine.slice/machine-qemu\x2d1\x2dos\x2dstaging.scope'
        self.assertEqual(stats.machine_name(scope), 'os-staging')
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

    def test_a_virtual_machine_is_measured_against_its_own_cores(self):
        home = tempfile.mkdtemp(prefix='terminate-test-')
        scope = os.path.join(home, r'machine-qemu\x2d3\x2dbuild\x2dbox.scope')
        for core in ('vcpu0', 'vcpu1'):
            os.makedirs(os.path.join(scope, 'libvirt', core))

        def used(microseconds):
            with open(os.path.join(scope, 'cpu.stat'), 'w') as f:
                f.write(f'usage_usec {microseconds}\nuser_usec 1\n')

        used(5_000_000)
        with open(os.path.join(scope, 'memory.stat'), 'w') as f:
            f.write(f'anon {3 * 2 ** 30}\nfile 4096\n')
        real, stats.MACHINES = stats.MACHINES, os.path.join(home, 'machine-qemu*.scope')
        try:
            monitor = stats.Monitor()
            machine, = monitor.snapshot()['machines']
            self.assertEqual((machine['name'], machine['percent'], machine['detail']),
                             ('build-box', 0, '2 cores · 3.0 GB'))  # it used nothing since the last reading
            used(65_000_000)  # a minute of CPU time in an instant: more than two cores can do
            monitor.sample(0)
            self.assertEqual(monitor.snapshot()['machines'][0]['percent'], 100)
            os.remove(os.path.join(scope, 'cpu.stat'))  # it was shut down
            monitor.sample(0)
            self.assertEqual(monitor.snapshot()['machines'], [])
        finally:
            stats.MACHINES = real


if __name__ == '__main__':
    unittest.main()
