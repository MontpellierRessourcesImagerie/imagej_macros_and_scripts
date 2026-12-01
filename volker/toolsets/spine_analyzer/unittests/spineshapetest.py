import math
import sys
import unittest
from java.awt import Color
from ij import IJ
from ij.gui import NewImage
from ij.gui import Overlay
from ij.gui import PolygonRoi
from ij.gui import Roi
from ij.measure import Calibration
from ij.plugin import HyperStackConverter
from fr.cnrs.mri.cialib.segmentation import InstanceSegmentation
from fr.cnrs.mri.cialib.spineshape import SpineGeometry
from fr.cnrs.mri.cialib.spineshape import buildAdjacency
from fr.cnrs.mri.cialib.spineshape import createSkeletonRoi
from fr.cnrs.mri.cialib.spineshape import isSkeletonRoi
from fr.cnrs.mri.cialib.spineshape import longestPath
from fr.cnrs.mri.cialib.spineshape import measureSpineGeometry
from fr.cnrs.mri.cialib.spineshape import pathToPolyline
from fr.cnrs.mri.cialib.spineshape import pruneTerminalSpurs
from fr.cnrs.mri.cialib.spineshape import removeSkeletonOverlays

PX = 0.15
PY = 0.15
PZ = 0.4


def newCalibratedLabelImage(width, height, slices, unit="um"):
    image = NewImage.createShortImage("labels", width, height, slices, NewImage.FILL_BLACK)
    cal = Calibration()
    cal.pixelWidth = PX
    cal.pixelHeight = PY
    cal.pixelDepth = PZ
    cal.setUnit(unit)
    image.setCalibration(cal)
    return image


def fillRect(stack, z0, x, y, width, height, label, zCount=4):
    """Fill a rectangle in the given slices with the given label value."""
    z0 = int(z0)
    for z in range(z0, z0 + zCount):
        proc = stack.getProcessor(z + 1)
        proc.setValue(label)
        proc.fillRect(int(x), int(y), int(width), int(height))


class SpineShapeTest(unittest.TestCase):

    def setUp(self):
        unittest.TestCase.setUp(self)
        IJ.run("Close All")

    def tearDown(self):
        unittest.TestCase.tearDown(self)
        IJ.run("Close All")

    def testGeometryDefaults(self):
        geometry = SpineGeometry(7)
        self.assertEquals(7, geometry.label)
        self.assertTrue(math.isnan(geometry.geodesicDiameter))
        self.assertTrue(math.isnan(geometry.spineLength))
        self.assertEquals([], geometry.skeleton)

    def testStraightRodGeometry(self):
        image = newCalibratedLabelImage(200, 200, 20)
        stack = image.getStack()
        fillRect(stack, 8, 20, 60, 60, 3, 1, zCount=4)      # 60 voxels long, 3 wide
        geometries = measureSpineGeometry(image)
        self.assertIn(1, geometries)
        geometry = geometries[1]
        self.assertGreater(geometry.geodesicDiameter, 0.0)
        expected = 59 * PX                                   # center to center
        self.assertAlmostEqual(geometry.spineLength, expected, delta=0.75)
        self.assertGreaterEqual(geometry.geodesicDiameter, geometry.spineLength - 1e-9)
        self.assertGreaterEqual(len(geometry.skeleton), 2)

    def testEmptyLabelImage(self):
        image = newCalibratedLabelImage(100, 100, 4)
        self.assertEquals({}, measureSpineGeometry(image))

    def testSpurPruning(self):
        # A stem ending in a junction with two tips; only the shorter tip (the spur)
        # lies under the pruning threshold and is removed. The junction voxel itself
        # stays (under 26-connectivity it is a branching point by design).
        voxels = []
        for x in range(-5, 1):
            voxels.append((x, 0, 0))
        voxels.append((1, 0, 0))
        voxels.extend([(0, 1, 0), (0, 2, 0)])
        voxelSet = set(voxels)
        _, adjacency = buildAdjacency(voxels)
        calibration = Calibration()
        calibration.pixelWidth = PX
        calibration.pixelHeight = PY
        calibration.pixelDepth = PZ
        unpruned = pruneTerminalSpurs(voxelSet, adjacency, calibration, 0.0)
        pruned = pruneTerminalSpurs(voxelSet, adjacency, calibration, 0.4)
        rawLength, _ = longestPath(unpruned, adjacency, calibration)
        prunedLength, prunedPath = longestPath(pruned, adjacency, calibration)
        self.assertLess(prunedLength, rawLength - 1e-9)
        self.assertNotIn((0, 2, 0), pruned)
        self.assertIn((-5, 0, 0), pruned)
        self.assertIn((0, 0, 0), pruned)
        for point in prunedPath:
            self.assertEquals(0, point[1])
            self.assertEquals(0, point[2])
        self.assertEquals(len(unpruned), len(voxelSet))

    def testSpurPruningOnRod(self):
        # The same rod: with a terminal spur shorter than the threshold the pruning
        # must shorten (never lengthen) the measured spine length.
        image = newCalibratedLabelImage(200, 200, 20)
        stack = image.getStack()
        fillRect(stack, 8, 20, 100, 40, 3, 3, zCount=4)     # main rod 40 long
        fillRect(stack, 8, 58, 103, 4, 2, 3, zCount=4)       # short spur 4 voxels
        prunedGeometry = measureSpineGeometry(image, spineLengthPruningLength=0.4)[3]
        rawGeometry = measureSpineGeometry(image, spineLengthPruningLength=0.0)[3]
        self.assertLessEqual(prunedGeometry.spineLength, rawGeometry.spineLength + 1e-9)
        self.assertAlmostEqual(prunedGeometry.spineLength, 39 * PX, delta=0.75)

    def testSkeletonOverlayRoi(self):
        image = newCalibratedLabelImage(200, 200, 20)
        stack = image.getStack()
        fillRect(stack, 8, 20, 60, 40, 3, 5, zCount=4)
        geometry = measureSpineGeometry(image)[5]
        self.assertGreaterEqual(len(geometry.skeleton), 2)

        roi = createSkeletonRoi(5, geometry.skeleton, 7)
        self.assertIsNotNone(roi)
        self.assertEquals("Spine 5 skeleton", roi.getName())
        self.assertEquals(7, roi.getTPosition())
        self.assertEquals(Roi.POLYLINE, roi.getType())
        self.assertEquals(2, roi.getStrokeWidth())

        overlay = Overlay()
        roi.setImage(image)
        roi.setStrokeColor(Color(255, 255, 0))
        overlay.add(roi)
        dendriteRoi = PolygonRoi([10, 20, 30], [10, 20, 30], 3, Roi.POLYLINE)
        dendriteRoi.setName("5634-2252")
        dendriteRoi.setImage(image)
        overlay.add(dendriteRoi)
        image.setOverlay(overlay)
        self.assertEquals(2, overlay.size())
        removeSkeletonOverlays(image, 0)
        names = [name for name in (r.getName() for r in overlay.toArray())]
        self.assertEquals(1, overlay.size())
        self.assertIn("5634-2252", names)
        self.assertTrue(isSkeletonRoi(roi))
        self.assertFalse(isSkeletonRoi(dendriteRoi))

    def testPathToPolylineCoversWholePath(self):
        # A path that crosses several z-slices without any long run inside a single
        # slice, like the skeleton of a spine that runs diagonally through the stack.
        # The drawn polyline must cover the whole path, not only the (short) run of
        # the z-slice with the most voxels.
        path = [(10, 10, 0), (13, 12, 1), (16, 13, 2), (19, 14, 3), (22, 15, 3),
                (25, 16, 4)]
        points, zSlice = pathToPolyline(path)
        self.assertEquals(
            [(10, 10), (13, 12), (16, 13), (19, 14), (22, 15), (25, 16)], points)
        self.assertEquals(4, zSlice)  # 0-based z=3 (most common) -> one-based 4

    def testMeasureSpineGeometryThroughSegmentation(self):
        image = NewImage.createShortImage("integration", 200, 200, 2 * 12 * 1, NewImage.FILL_BLACK)
        hyper = HyperStackConverter.toHyperStack(image, 2, 12, 1)
        cal = Calibration()
        cal.pixelWidth = PX
        cal.pixelHeight = PY
        cal.pixelDepth = PZ
        cal.setUnit("um")
        hyper.setCalibration(cal)
        segmentation = InstanceSegmentation(hyper)
        labelChannel = segmentation.getLabelChannelIndex()
        # Draw a horizontal rod into the label channel of frame 1
        hyper.setPosition(labelChannel, 5, 1)
        proc = hyper.getProcessor()
        proc.setValue(1)
        proc.fillRect(20, 50, 60, 3)
        geometrines = segmentation.measureSpineGeometry(1)
        self.assertIn(1, geometrines)
        geometry = geometrines[1]
        self.assertGreater(geometry.geodesicDiameter, 0.0)
        self.assertGreater(geometry.spineLength, 0.0)


def suite():
    suite = unittest.TestSuite()
    suite.addTest(SpineShapeTest('testGeometryDefaults'))
    suite.addTest(SpineShapeTest('testStraightRodGeometry'))
    suite.addTest(SpineShapeTest('testEmptyLabelImage'))
    suite.addTest(SpineShapeTest('testSpurPruning'))
    suite.addTest(SpineShapeTest('testSpurPruningOnRod'))
    suite.addTest(SpineShapeTest('testSkeletonOverlayRoi'))
    suite.addTest(SpineShapeTest('testPathToPolylineCoversWholePath'))
    suite.addTest(SpineShapeTest('testMeasureSpineGeometryThroughSegmentation'))
    return suite


def main():
    runner = unittest.TextTestRunner(sys.stdout, verbosity=2)
    result = runner.run(suite())
    # Explicit flush: Fiji's --run may otherwise drop the trailing summary lines
    # written right before interpreter shutdown.
    sys.stdout.flush()
    if not result.wasSuccessful():
        sys.exit(1)


if __name__ == "__main__":
    main()
