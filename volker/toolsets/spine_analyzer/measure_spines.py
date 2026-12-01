import os
from ij import IJ
from ij import Prefs
from ij.gui import GenericDialog
from fr.cnrs.mri.cialib.neurons import Dendrites
from fr.cnrs.mri.cialib.segmentation import InstanceSegmentation


URL = "https://github.com/MontpellierRessourcesImagerie/imagej_macros_and_scripts/wiki/Spine-Analyzer"
SAVE_OPTIONS = True
SHOW_DENDRITE_MEASUREMENTS = False
SHOW_SPINE_MEASUREMENTS = False
SHOW_ALL_SPINE_MEASUREMENTS = True
MEASURE_SPINE_GEOMETRY = True
SHOW_SKELETON_OVERLAY = True


def main():   
    optionsOnly = Prefs.get("mri.options.only", "false")
    if  not showDialog():
        return
    if optionsOnly=="true":
        return
    image = IJ.getImage()
    segmentation = InstanceSegmentation(image)
    dendrites = Dendrites(segmentation)
    if MEASURE_SPINE_GEOMETRY or SHOW_SKELETON_OVERLAY:
        dendrites.measureSpineGeometry(showOverlay=SHOW_SKELETON_OVERLAY)
    if SHOW_DENDRITE_MEASUREMENTS or SHOW_SPINE_MEASUREMENTS:
        dendrites.measure()
    if SHOW_SPINE_MEASUREMENTS:
        table = dendrites.reportSpines()
        table.show("Spine Measurements")
    if SHOW_DENDRITE_MEASUREMENTS:
        table = dendrites.reportDendrites()
        table.show("Dendrite Measurements")
    if SHOW_ALL_SPINE_MEASUREMENTS:
        table = dendrites.reportAllSpines()
        table.show("All Spines Measurements")


def showDialog():
    global SHOW_DENDRITE_MEASUREMENTS, SHOW_SPINE_MEASUREMENTS, SHOW_ALL_SPINE_MEASUREMENTS, URL, SAVE_OPTIONS, MEASURE_SPINE_GEOMETRY, SHOW_SKELETON_OVERLAY
    if  os.path.exists(getOptionsPath()):
        loadOptions()
    gd = GenericDialog("Measure Spines Options"); 
    gd.addCheckbox("Show_Dendrite Measurements", SHOW_DENDRITE_MEASUREMENTS)
    gd.addCheckbox("Show_Spine Measurements", SHOW_SPINE_MEASUREMENTS)
    gd.addCheckbox("Show_All Spine Measurements", SHOW_ALL_SPINE_MEASUREMENTS)
    gd.addCheckbox("Measure_Spine Geometry", MEASURE_SPINE_GEOMETRY)
    gd.addCheckbox("Show_Skeleton Overlay", SHOW_SKELETON_OVERLAY)
    gd.addCheckbox("Save Options", SAVE_OPTIONS)
    gd.addHelp(URL)
    gd.showDialog()
    if gd.wasCanceled():
        return False
    SHOW_DENDRITE_MEASUREMENTS = gd.getNextBoolean()
    SHOW_SPINE_MEASUREMENTS = gd.getNextBoolean()
    SHOW_ALL_SPINE_MEASUREMENTS = gd.getNextBoolean()
    MEASURE_SPINE_GEOMETRY = gd.getNextBoolean()
    SHOW_SKELETON_OVERLAY = gd.getNextBoolean()
    SAVE_OPTIONS = gd.getNextBoolean()
    if SAVE_OPTIONS:
        saveOptions()
    return True


def getOptionsPath():
    pluginsPath = IJ.getDirectory("plugins")
    optionsPath = pluginsPath + "Spine-Analyzer/sams-options.txt"
    return optionsPath


def getOptionsString():
    global SHOW_DENDRITE_MEASUREMENTS, SHOW_SPINE_MEASUREMENTS, SHOW_ALL_SPINE_MEASUREMENTS, MEASURE_SPINE_GEOMETRY, SHOW_SKELETON_OVERLAY
    optionsString = ""
    if SHOW_DENDRITE_MEASUREMENTS:
        optionsString = optionsString + "show_dendrite "
    if SHOW_SPINE_MEASUREMENTS:
        optionsString = optionsString + "show_spine "
    if SHOW_ALL_SPINE_MEASUREMENTS:
        optionsString = optionsString + "show_all "
    # The geometry options are on by default. Their state is stored with an
    # explicit "on"/"off" token, so that a "no_..." token in the options file
    # keeps an option off whereas a missing token (as in options files written
    # before the geometry options existed) leaves the default "on" state.
    if MEASURE_SPINE_GEOMETRY:
        optionsString = optionsString + "measure_geometry "
    else:
        optionsString = optionsString + "no_measure_geometry "
    if SHOW_SKELETON_OVERLAY:
        optionsString = optionsString + "show_skeleton "
    else:
        optionsString = optionsString + "no_show_skeleton "
    return optionsString



def saveOptions():
    optionsString = getOptionsString()
    IJ.saveString(optionsString, getOptionsPath())
    
    
def loadOptions(): 
    global SHOW_DENDRITE_MEASUREMENTS, SHOW_SPINE_MEASUREMENTS, SHOW_ALL_SPINE_MEASUREMENTS, MEASURE_SPINE_GEOMETRY, SHOW_SKELETON_OVERLAY
    optionsPath = getOptionsPath()
    optionsString = IJ.openAsString(optionsPath)
    optionsString = optionsString.replace("\n", "")
    options = optionsString.split(" ")
    SHOW_DENDRITE_MEASUREMENTS = False
    SHOW_SPINE_MEASUREMENTS = False
    SHOW_ALL_SPINE_MEASUREMENTS = False
    # The geometry options are on by default. Only an explicit "no_..." token
    # in the options file turns them off; options files written before the
    # geometry options existed therefore stay with the default "on" state.
    MEASURE_SPINE_GEOMETRY = True
    SHOW_SKELETON_OVERLAY = True
    for option in options:
        if option == "show_dendrite":
            SHOW_DENDRITE_MEASUREMENTS = True
        if option == "show_spine":    
            SHOW_SPINE_MEASUREMENTS = True
        if option == "show_all":
            SHOW_ALL_SPINE_MEASUREMENTS = True
        if option == "measure_geometry":
            MEASURE_SPINE_GEOMETRY = True
        if option == "no_measure_geometry":
            MEASURE_SPINE_GEOMETRY = False
        if option == "show_skeleton":
            SHOW_SKELETON_OVERLAY = True
        if option == "no_show_skeleton":
            SHOW_SKELETON_OVERLAY = False
            
            
main()