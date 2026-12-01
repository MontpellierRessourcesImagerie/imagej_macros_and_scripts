import unittest
import sys
import fr.cnrs.mri.cialib.unittests.segmentationtest as segmentationtest
import fr.cnrs.mri.cialib.unittests.stackutilstest as stackutilstest
import fr.cnrs.mri.cialib.unittests.neuronstest as neuronstest
import fr.cnrs.mri.cialib.unittests.spineshapetest as spineshapetest

suites = []
suites.append(unittest.defaultTestLoader.loadTestsFromModule(segmentationtest))
suites.append(unittest.defaultTestLoader.loadTestsFromModule(stackutilstest))
suites.append(unittest.defaultTestLoader.loadTestsFromModule(neuronstest))
suites.append(unittest.defaultTestLoader.loadTestsFromModule(spineshapetest))


print(suites)
from java.lang import System

allTests = unittest.TestSuite()
def main():
    runner = unittest.TextTestRunner(sys.stdout, verbosity=2)
    for suite in suites:
        allTests.addTests(suite)
    result = runner.run(allTests)
    # Flush before exiting: Fiji --run may otherwise drop the trailing summary
    # lines written right before interpreter shutdown. Exit explicitly because
    # background non-daemon worker threads (e.g. MorphoLibJ's cached thread
    # pool) would otherwise prevent the JVM from shutting down, leaving the
    # process hanging forever at ~0% CPU after the tests have finished.
    sys.stdout.flush()
    if result.wasSuccessful():
        System.exit(0)
    System.exit(1)



if __name__ == "__main__":
    main()