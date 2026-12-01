###############################################################################################
##
## spineshape.py
##
## Measurement of the shape of dendritic spines, i.e. their geodesic diameter and
## the length of their skeleton. The skeleton of a spine is also made available
## so that it can be displayed as an overlay roi in the image.
##
## (c) 2024 INSERM
##
## written by Volker Baecker at the MRI-Center for Image Analysis (MRI-CIA - https://www.mri.cnrs.fr/en/data-analysis.html)
##
## spineshape.py is free software under the MIT license.
## 
## MIT License
##
## Copyright (c) 2024 INSERM
##
## Permission is hereby granted, free of charge, to any person obtaining a copy
## of this software and associated documentation files (the "Software"), to deal
## in the Software without restriction, including without limitation the rights
## to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
## copies of the Software, and to permit persons to whom the Software is
## furnished to do so, subject to the following conditions:
##
## The above copyright notice and this permission notice shall be included in all
## copies or substantial portions of the Software.
##
## THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
## IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
## FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
## AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
## LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
## OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
## SOFTWARE.
## 
################################################################################################

import math
import heapq
from java.awt import Color
from ij import IJ
from ij import ImagePlus
from ij import ImageStack
from ij.gui import PolygonRoi
from ij.gui import Roi
from ij.measure import Calibration
from inra.ijpb.binary.distmap import ChamferMask3D
from inra.ijpb.geometry import Box3D
from inra.ijpb.label import LabelImages
from inra.ijpb.measure.region3d import BoundingBox3D
from inra.ijpb.measure.region3d import GeodesicDiameter3D


#: Constant used to determine the calibration to be used if the image has none.
_NO_CALIBRATION_PIXEL_SIZE = 1.0
#: Default length (in calibrated units) below which terminal skeleton branches
#: ("spurs") are removed before the longest path is computed. Use 0 to switch
#: spur pruning off.
DEFAULT_SPINE_LENGTH_PRUNING_LENGTH = 0.4
#: Margin (in voxels) added on each side when a label is cropped for skeletonization.
_SKELETON_CROP_MARGIN = 2
#: Margin (in voxels) added on each side of a label when it is isolated before
#: the geodesic diameter is measured. The label is only analyzed in a small
#: image cropped to its bounding box plus this margin.
_GEODESIC_DIAMETER_CROP_MARGIN = 2

#: The 26 neighbors of a voxel (offsets in all three dimensions).
OFFSETS = [(dx, dy, dz) for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
           if not (dx == 0 and dy == 0 and dz == 0)]

#: Prefix and suffix used for the names of the overlay rois showing the skeletons.
SKELETON_ROI_NAME_PREFIX = "Spine "
SKELETON_ROI_NAME_SUFFIX = " skeleton"
#: Stroke color (yellow) and width of the skeleton overlay rois.
SKELETON_ROI_COLOR = Color(255, 255, 0)
SKELETON_ROI_STROKE_WIDTH = 2


class SpineGeometry:
    """The geometry measurements of a single spine (a label in the segmentation).
    """

    def __init__(self, label):
        self.label = label
        self.geodesicDiameter = float('NaN')
        self.spineLength = float('NaN')
        self.skeleton = []


def measureSpineGeometry(labelImage, spineLengthPruningLength=DEFAULT_SPINE_LENGTH_PRUNING_LENGTH, reportProgress=None):
    """Measure the geometry of all spines in a label image.

    Each label (spine) is first isolated into a small image containing only the
    label and a small margin, using the MorphoLibJ LabelImages.cropLabel command.
    The geodesic diameter is then measured by the GeodesicDiameter3D analyzeRegions
    command on this small image instead of on the whole stack, so that the
    computation time only depends on the size of the spines and not on the size
    of the image.

    :param labelImage: an ImagePlus containing only one channel and one frame with
        the labels of the spines.
    :param spineLengthPruningLength: the length (in calibrated units) below which
        terminal spur branches of the skeleton are removed before the spine length
        is computed. Use 0 to switch spur pruning off.
    :param reportProgress: an optional callback called before each label is
        measured, with the arguments (index, count, label), so that the progress
        of the measurement can be shown in a log window.
    :return: a dictionary mapping each label to a :class:`SpineGeometry` object
        with the geodesic diameter (MorphoLibJ) and the spine length (longest path
        in a spur-pruned skeleton) in calibrated units, as well as the skeleton
        path used for the measurement.
    """
    calibration = getCalibration(labelImage)
    stack = labelImage.getStack()
    labels = list(LabelImages.findAllLabels(stack))
    if not labels:
        return {}
    pixelWidth = calibration.pixelWidth
    pixelHeight = calibration.pixelHeight
    pixelDepth = calibration.pixelDepth
    isCubic = pixelWidth == pixelHeight and pixelHeight == pixelDepth
    voxelSize = min(pixelWidth, pixelHeight, pixelDepth)
    diameterAnalyzer = GeodesicDiameter3D(ChamferMask3D.BORGEFORS)
    geometries = {}
    for index, label in enumerate(labels):
        if reportProgress:
            reportProgress(index, len(labels), label)
        geometry = SpineGeometry(label)
        # Isolate the label in a small image. The cropLabel command alone would
        # need cubic voxels for the geodesic diameter. A small crop of a few
        # voxels per side is resampled, which is much cheaper than resampling
        # the whole stack.
        cropStack = LabelImages.cropLabel(stack, label, _GEODESIC_DIAMETER_CROP_MARGIN)
        cubicStack = cropStack
        cubicCalibration = calibration
        if not isCubic:
            cubicStack = resampleToCubic(cropStack, pixelWidth, pixelHeight, pixelDepth, voxelSize)
            cubicCalibration = Calibration()
            cubicCalibration.pixelWidth = voxelSize
            cubicCalibration.pixelHeight = voxelSize
            cubicCalibration.pixelDepth = voxelSize
            cubicCalibration.setUnit(calibration.getUnit())
        diameter = diameterAnalyzer.analyzeRegions(cubicStack, cubicCalibration).get(255)
        if diameter:
            geometry.geodesicDiameter = diameter.diameter * voxelSize
        measureSkeleton(labelImage, label, geometry, calibration, spineLengthPruningLength)
        geometries[label] = geometry
    return geometries


def resampleToCubic(stack, pixelWidth, pixelHeight, pixelDepth, voxelSize):
    """Resample the given stack to cubic voxels of the given size using a
    nearest-neighbour interpolation, so that the labels of the original stack are
    preserved.
    """
    width = stack.getWidth()
    height = stack.getHeight()
    depth = stack.getSize()
    newWidth = max(1, int(round(width * pixelWidth / voxelSize)))
    newHeight = max(1, int(round(height * pixelHeight / voxelSize)))
    newDepth = max(1, int(round(depth * pixelDepth / voxelSize)))
    cubicStack = ImageStack.create(newWidth, newHeight, newDepth, 16)
    for z in range(0, newDepth):
        sourceZ = nearestIndex((z + 0.5) * voxelSize, pixelDepth, depth)
        source = stack.getProcessor(sourceZ + 1)
        target = cubicStack.getProcessor(z + 1)
        for y in range(0, newHeight):
            sourceY = nearestIndex((y + 0.5) * voxelSize, pixelHeight, height)
            for x in range(0, newWidth):
                sourceX = nearestIndex((x + 0.5) * voxelSize, pixelWidth, width)
                target.set(x, y, source.get(sourceX, sourceY))
    return cubicStack


def nearestIndex(physicalPosition, pixelSize, size):
    """Answer the index of the pixel that is nearest to the given physical
    position on an axis of the given pixel size.
    """
    index = int(physicalPosition / pixelSize)
    if index < 0:
        return 0
    if index > size - 1:
        return size - 1
    return index


def getCalibration(image):
    """Answer the calibration of the image, using a default of one pixel per unit
    if the calibration is not set.
    """
    calibration = image.getCalibration()
    if calibration is None:
        calibration = Calibration()
    if calibration.pixelWidth <= 0:
        calibration.pixelWidth = _NO_CALIBRATION_PIXEL_SIZE
    if calibration.pixelHeight <= 0:
        calibration.pixelHeight = _NO_CALIBRATION_PIXEL_SIZE
    if calibration.pixelDepth <= 0:
        calibration.pixelDepth = _NO_CALIBRATION_PIXEL_SIZE
    return calibration


def measureSkeleton(labelImage, label, geometry, calibration, spineLengthPruningLength):
    """Compute the length of the skeleton of the given label and the skeleton path
    and store them in the given geometry.
    """
    stack = labelImage.getStack()
    box = boundingBox(stack, label)
    voxels = skeletonVoxels(stack, box, label)
    if len(voxels) < 2:
        geometry.spineLength = 0.0
        geometry.skeleton = list(voxels)
        return
    voxelSet, adjacency = buildAdjacency(voxels)
    component = largestComponent(voxelSet, adjacency)
    if len(component) < 2:
        geometry.spineLength = 0.0
        geometry.skeleton = list(component)
        return
    pruned = pruneTerminalSpurs(component, adjacency, calibration, spineLengthPruningLength)
    longest, path = longestPath(pruned, adjacency, calibration)
    path = simplifyPath(path, calibration)
    geometry.spineLength = pathLength(path, calibration)
    geometry.skeleton = path


def boundingBox(stack, label):
    """Answer the bounding box of the given label in the stack in voxel coordinates.
    The box has x, y, z values of (firstIndex, lastIndex + 1), i.e. the maximum values
    are exclusive.
    """
    boxes = BoundingBox3D.boundingBoxes(stack, [label], None)
    if len(boxes) < 1:
        return None
    return boxes[0]


def skeletonVoxels(stack, box, label):
    """Create a binary mask of the given label, skeletonize it and answer the
    skeleton voxels as a list of (x, y, z) coordinates in the coordinate system of
    the original stack (z starts at 0).
    """
    if box is None:
        return []
    margin = _SKELETON_CROP_MARGIN
    # Isolate the label with a margin into a small binary image using the
    # MorphoLibJ LabelImages.cropLabel command.
    crop = LabelImages.cropLabel(stack, label, margin)
    mask = ImagePlus("skeleton mask", crop)
    skeletonize(mask)
    xMin = int(box.getXMin()) - margin
    yMin = int(box.getYMin()) - margin
    zMin = int(box.getZMin()) - margin
    voxels = []
    maskStack = mask.getStack()
    for cropZ in range(0, maskStack.getSize()):
        processor = maskStack.getProcessor(cropZ + 1)
        for y in range(0, maskStack.getHeight()):
            for x in range(0, maskStack.getWidth()):
                if processor.get(x, y) > 0:
                    voxels.append((x + xMin, y + yMin, cropZ + zMin))
    return voxels


def skeletonize(mask):
    """Thin the binary mask (an ImagePlus with a stack) to its skeleton in place,
    using the Skeletonize3D plugin.
    """
    from sc.fiji.skeletonize3D import Skeletonize3D_
    skeletonizer = Skeletonize3D_()
    skeletonizer.setup("", mask)
    skeletonizer.run(mask.getProcessor())


def buildAdjacency(voxels):
    """Build the 26-connectivity voxel graph of the given skeleton voxels.
    Answers a tuple (voxelSet, adjacency) where adjacency maps each voxel to the
    list of its neighbor voxels.
    """
    voxelSet = set(voxels)
    adjacency = {}
    for voxel in voxels:
        x, y, z = voxel
        neighbors = []
        for dx, dy, dz in OFFSETS:
            neighbor = (x + dx, y + dy, z + dz)
            if neighbor in voxelSet:
                neighbors.append(neighbor)
        adjacency[voxel] = neighbors
    return voxelSet, adjacency


def largestComponent(voxelSet, adjacency):
    """Answer the connected component (26-connectivity) with the most voxels.
    """
    seen = set()
    largest = []
    for voxel in voxelSet:
        if voxel in seen:
            continue
        component = []
        stack = [voxel]
        seen.add(voxel)
        while stack:
            node = stack.pop()
            component.append(node)
            for neighbor in adjacency[node]:
                if neighbor not in seen and neighbor in voxelSet:
                    seen.add(neighbor)
                    stack.append(neighbor)
        if len(component) > len(largest):
            largest = component
    return largest


def edgeWeight(a, b, calibration):
    """Answer the calibrated distance between two directly neighboring voxels.
    """
    dx = abs(a[0] - b[0]) * calibration.pixelWidth
    dy = abs(a[1] - b[1]) * calibration.pixelHeight
    dz = abs(a[2] - b[2]) * calibration.pixelDepth
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def pruneTerminalSpurs(voxels, adjacency, calibration, thresholdLength):
    """Remove terminal branches of the skeleton that are shorter than the given
    threshold. A terminal branch is a path from a leaf down to the nearest branching
    point. Branches that lead from one leaf to another (i.e. the main path) are never
    removed. If the threshold is zero or negative no pruning is done.
    """
    if thresholdLength <= 0:
        return set(voxels)
    remaining = set(voxels)
    while True:
        degrees = {}
        for voxel in remaining:
            degrees[voxel] = len([neighbor for neighbor in adjacency[voxel] if neighbor in remaining])
        leaves = [voxel for voxel in remaining if degrees[voxel] == 1]
        junctions = [voxel for voxel in remaining if degrees[voxel] >= 3]
        if not leaves or not junctions:
            break
        pruned = False
        for leaf in leaves:
            if leaf not in remaining:
                continue
            branchPath, branchNode = walkInwards(leaf, remaining, adjacency)
            if branchNode is None:
                continue
            degreesOfBranchNode = len([neighbor for neighbor in adjacency[branchNode] if neighbor in remaining])
            if degreesOfBranchNode < 3:
                continue
            branchLength = 0.0
            for index in range(0, len(branchPath) - 1):
                branchLength = branchLength + edgeWeight(branchPath[index], branchPath[index + 1], calibration)
            if branchPath:
                branchLength = branchLength + edgeWeight(branchPath[-1], branchNode, calibration)
            if branchLength <= thresholdLength:
                for voxel in branchPath:
                    remaining.discard(voxel)
                pruned = True
        if not pruned:
            break
    return remaining


def walkInwards(start, remaining, adjacency):
    """Walk from the given leaf along the branch towards the nearest branching
    point. Answers a tuple (branchPath, branchPoint) where branchPath is the list of
    voxels from the leaf (inclusive) up to the voxel before the branching point and
    branchPoint is the first voxel with more than two remaining neighbors.
    """
    previous = None
    node = start
    branchPath = []
    while True:
        neighbors = [neighbor for neighbor in adjacency[node] if neighbor in remaining and neighbor != previous]
        if len(neighbors) < 1:
            return branchPath, node
        if len(neighbors) >= 2:
            return branchPath, node
        branchPath.append(node)
        previous = node
        node = neighbors[0]


def longestPath(voxels, adjacency, calibration):
    """Answer the longest path in the (tree-like) skeleton as a tuple (length, path)
    with the length in calibrated units and the path as the ordered list of the
    voxels of the skeleton.
    """
    if len(voxels) < 2:
        return 0.0, list(voxels)
    nodeList = list(voxels)
    start, _, parentStart = dijkstra(nodeList[0], voxels, adjacency, calibration)
    end, distances, parentEnd = dijkstra(start, voxels, adjacency, calibration)
    length = distances[end]
    path = []
    node = end
    while node is not None:
        path.append(node)
        node = parentEnd[node]
    path.reverse()
    return length, path


def dijkstra(start, voxels, adjacency, calibration):
    """Answer (farthestVoxel, distances, parentVoxels) of a single-source Dijkstra
    traversal of the voxel graph restricted to the given voxels.
    """
    distances = {}
    parent = {}
    distances[start] = 0.0
    parent[start] = None
    queue = [(0.0, start)]
    while queue:
        distance, node = heapq.heappop(queue)
        if distance > distances[node]:
            continue
        for neighbor in adjacency[node]:
            if neighbor not in voxels:
                continue
            newDistance = distance + edgeWeight(node, neighbor, calibration)
            currentDistance = distances.get(neighbor)
            if currentDistance is None or newDistance < currentDistance:
                distances[neighbor] = newDistance
                parent[neighbor] = node
                heapq.heappush(queue, (newDistance, neighbor))
    farthest = max(distances, key=distances.get)
    return farthest, distances, parent


def skeletonPathSmoothingEpsilon(calibration):
    """Answer the epsilon (in calibrated units) used when measuring the length of a
    skeleton path.

    A digital skeleton zig-zags between directly neighboring voxels: between two
    from its voxels that are followed along the path, the path takes small
    axes-aligned and diagonal steps. Measuring the raw voxel path length therefore
    overestimates the true length of the spine (or of a curved structure in
    general). The length is thus measured on a simplified polyline through the
    skeleton voxels; the epsilon of the simplification is the largest physical
    voxel size, so that single-voxel stair-casing is removed.
    """
    return max(calibration.pixelWidth, calibration.pixelHeight, calibration.pixelDepth)


def pathLength(path, calibration):
    """Answer the length (in calibrated units) of the given polyline through
    voxels.
    """
    total = 0.0
    for index in range(0, len(path) - 1):
        total = total + edgeWeight(path[index], path[index + 1], calibration)
    return total


def simplifyPath(path, calibration, epsilon=None):
    """Answer a simplified version of the given voxel path using the
    Ramer-Douglas-Peucker algorithm.

    The answer is a subsequence of the points of the given path that still
    represents the overall course of the path, with single-voxel stair-casing
    removed. The epsilon (in calibrated units) defaults to the largest physical
    voxel size.
    """
    if len(path) < 3:
        return list(path)
    if epsilon is None:
        epsilon = skeletonPathSmoothingEpsilon(calibration)
    pixelWidth = calibration.pixelWidth
    pixelHeight = calibration.pixelHeight
    pixelDepth = calibration.pixelDepth
    physical = [(x * pixelWidth, y * pixelHeight, z * pixelDepth) for (x, y, z) in path]
    indices = _simplifyPathIndices(physical, 0, len(path) - 1, epsilon)
    return [path[index] for index in indices]


def _simplifyPathIndices(physical, first, last, epsilon):
    """Answer the indices kept by the Ramer-Douglas-Peucker algorithm applied to
    the given list of physical coordinates between the two given indices.
    """
    if last - first < 2:
        return [first, last]
    start = physical[first]
    end = physical[last]
    maximum = 0.0
    index = -1
    for i in range(first + 1, last):
        distance = _perpendicularDistance(physical[i], start, end)
        if distance > maximum:
            maximum = distance
            index = i
    if maximum > epsilon and index >= 0:
        left = _simplifyPathIndices(physical, first, index, epsilon)
        right = _simplifyPathIndices(physical, index, last, epsilon)
        return left[:-1] + right
    return [first, last]


def _perpendicularDistance(point, start, end):
    """Answer the distance of the given point from the segment between the two
    given points.
    """
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    dz = end[2] - start[2]
    segmentLengthSquared = dx * dx + dy * dy + dz * dz
    if segmentLengthSquared <= 0.0:
        return math.sqrt((point[0] - start[0]) ** 2 + (point[1] - start[1]) ** 2 + (point[2] - start[2]) ** 2)
    t = ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy + (point[2] - start[2]) * dz) / segmentLengthSquared
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    projection = (start[0] + t * dx, start[1] + t * dy, start[2] + t * dz)
    return math.sqrt((point[0] - projection[0]) ** 2 + (point[1] - projection[1]) ** 2 + (point[2] - projection[2]) ** 2)


def pathToPolyline(path):
    """Transform the longest skeleton path into the 2D points of a polyline and the
    z-position of the slice to display it on.

    Since a polygon roi of ImageJ is a 2D shape, the 3D skeleton path is projected
    onto the z-slice with the most path voxels (ties are resolved towards the
    median z-slice of the path). Projecting the whole path ensures that the drawn
    polyline follows the full course of the skeleton and never covers only a small
    part of the spine, which would happen if only the longest run of path voxels
    inside a single z-slice were kept. Consecutive identical points are removed.
    Answers a tuple (points, zSlice) with zSlice the one-based slice index, or
    (None, 1) if the path does not contain at least two voxels.
    """
    if not path or len(path) < 2:
        return None, 1
    zCounts = {}
    for (x, y, z) in path:
        zCounts[z] = zCounts.get(z, 0) + 1
    zValues = sorted(zCounts.keys())
    medianZ = zValues[len(zValues) / 2]
    bestZ = max(zValues, key=lambda z: (zCounts[z], -abs(z - medianZ)))
    points = [(x, y) for (x, y, z) in path]
    cleanedPoints = []
    for point in points:
        if not cleanedPoints or cleanedPoints[-1] != point:
            cleanedPoints.append(point)
    if len(cleanedPoints) < 2:
        return None, bestZ + 1
    return cleanedPoints, bestZ + 1


def skeletonRoiName(label):
    """Answer the name used for the overlay roi of the skeleton of the given label.
    """
    return SKELETON_ROI_NAME_PREFIX + str(label) + SKELETON_ROI_NAME_SUFFIX


def isSkeletonRoi(roi):
    """Answer whether the given roi is a skeleton overlay roi of this tool.
    """
    name = roi.getName()
    return bool(name) and name.startswith(SKELETON_ROI_NAME_PREFIX) and name.endswith(SKELETON_ROI_NAME_SUFFIX)


def removeSkeletonOverlays(image, frame=0):
    """Remove the skeleton overlay rois from the overlay of the given image.
    If frame is given (not zero) only the skeleton overlays of that frame are removed.
    """
    overlay = image.getOverlay()
    if not overlay:
        return
    for roi in list(overlay.toArray()):
        if frame != 0 and roi.getTPosition() != frame:
            continue
        if isSkeletonRoi(roi):
            overlay.remove(roi)


def createSkeletonRoi(label, path, frame):
    """Create a polyline roi representing the given skeleton path in the given frame.
    Answer None if the path is too short to be represented as a polyline.
    """
    points, zSlice = pathToPolyline(path)
    if not points:
        return None
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    roi = PolygonRoi(xs, ys, len(xs), Roi.POLYLINE)
    roi.setName(skeletonRoiName(label))
    roi.setStrokeColor(SKELETON_ROI_COLOR)
    roi.setStrokeWidth(SKELETON_ROI_STROKE_WIDTH)
    roi.setPosition(0, zSlice, frame)
    return roi
