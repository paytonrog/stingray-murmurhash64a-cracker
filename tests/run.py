#!/usr/bin/env python3
"""Run the test suite and print a summary (the same as `python -m unittest discover -s tests -t .`).

  python tests/run.py                 # CPU suite
  python tests/run.py --quick         # skip the names re-hash and the build/vet/PTX tests (STINGRAY_TEST_QUICK=1)
  python tests/run.py --gpu           # also the GPU tool tests (STINGRAY_TEST_GPU=1; set STINGRAY_GPUQ to your queue)
  python tests/run.py -k engine       # only tests whose name contains "engine" (unittest -k)
  python tests/run.py -v              # one line per test
"""
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    args = sys.argv[1:]
    if '--quick' in args:
        os.environ['STINGRAY_TEST_QUICK'] = '1'
    if '--gpu' in args:
        os.environ['STINGRAY_TEST_GPU'] = '1'
    verbosity = 2 if '-v' in args else 1
    pats = [args[i + 1] for i, a in enumerate(args) if a == '-k' and i + 1 < len(args)]
    sys.path.insert(0, ROOT)
    loader = unittest.TestLoader()
    if pats:
        loader.testNamePatterns = ['*%s*' % p for p in pats]
    suite = loader.discover(os.path.join(ROOT, 'tests'), top_level_dir=ROOT)
    t0 = time.time()
    result = unittest.TextTestRunner(verbosity=verbosity).run(suite)
    from tests import support
    print('\nsummary: %d run, %d failures, %d errors, %d skipped, %d expected failures, %d unexpected successes, '
          '%.1f s' % (result.testsRun, len(result.failures), len(result.errors), len(result.skipped),
                      len(result.expectedFailures), len(result.unexpectedSuccesses), time.time() - t0))
    for test, why in result.skipped:
        print('  skipped  %s: %s' % (test.id().replace('tests.', ''), why[:200]))
    for test, _ in result.expectedFailures:
        print('  expected failure (known bug)  %s' % test.id().replace('tests.', ''))
    for test in result.unexpectedSuccesses:
        print('  UNEXPECTED SUCCESS (bug fixed? remove its expectedFailure)  %s' % test.id().replace('tests.', ''))
    if support.GPU_STATS:
        print('  GPU runs: %d, %.1f s wall in total (queue wait included)' %
              (len(support.GPU_STATS), sum(s for _, s in support.GPU_STATS)))
    sys.exit(0 if result.wasSuccessful() else 1)


if __name__ == '__main__':
    main()
