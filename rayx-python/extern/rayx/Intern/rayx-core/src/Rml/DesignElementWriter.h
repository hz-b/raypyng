#pragma once

#include <cmath>
#include <sstream>
#include <filesystem>
#include <random>
#include <stdexcept>
#include <string>
#include <vector>

#include "Beamline/Beamline.h"
#include "Beamline/Definitions.h"
#include "Beamline/StringConversion.h"
#include "Core.h"
#include "Element/Cutout.h"

namespace rayx {

/**
 * Set all Parameters for each optical Element a RML file can define.
 * Set all mandatory parameters is called for every element without exception.
 * This only works in combi with the xml parser.
 */

void getSurfaceCoating(xml::Parser parser, DesignElement* de) {
    if (parser.parseSurfaceCoatingType() == SurfaceCoatingType::SubstrateOnly) {
        de->setSurfaceCoatingType(parser.parseSurfaceCoatingType());
        return;
    } else if (parser.parseSurfaceCoatingType() == SurfaceCoatingType::OneCoating) {
        de->setSurfaceCoatingType(parser.parseSurfaceCoatingType());
        de->setMaterialCoating(parser.parseMaterialCoating());
        de->setThicknessCoating(parser.parseThicknessCoating());
        de->setRoughnessCoating(parser.parseRoughnessCoating());
    } else if (parser.parseSurfaceCoatingType() == SurfaceCoatingType::MultipleCoatings) {
        de->setSurfaceCoatingType(parser.parseSurfaceCoatingType());
        de->setMultilayerCoating(parser.parseCoating());
        return;
    }
}

void setAllMandatory(xml::Parser parser, DesignElement* de, DesignPlane dp) {
    de->setName(parser.name());
    de->setType(parser.type());

    de->setPosition(parser.parsePosition());
    de->setOrientation(parser.parseOrientation());

    de->setSlopeError(parser.parseSlopeError());
    de->setAzimuthalAngle(parser.parseAzimuthalAngle());
    de->setMaterial(parser.parseMaterial());
    double substrateRoughness = 0;
    xml::paramDouble(parser.node, "roughnessSubstrate", &substrateRoughness);
    de->setRoughnessSubstrate(substrateRoughness);

    de->setSurfaceCoatingType(SurfaceCoatingType::SubstrateOnly);
    de->setDesignPlane(dp);
    if(de->getType()==ElementType::Aperture) de->setCutout(Cutout::Unlimited{});
    else de->setCutout(parser.parseCutout(dp, ElementTypeToString.at(parser.type())));
}

void getImageplane(xml::Parser parser, DesignElement* de) {
    setAllMandatory(parser, de, DesignPlane::XY);
    de->setCurvatureType(CurvatureType::Plane);
    de->setBehaviourType(BehaviourType::ImagePlane);
    if (parser.node->first_attribute("rayxPassiveMonitor"))
        de->m_elementParameters["passiveMonitor"] = true;
}

void getAperture(xml::Parser parser, DesignElement* de) {
    const std::string name=parser.name();
    int shape=0, mask=0;
    if (!xml::paramInt(parser.node,"geometricalShape",&shape) || shape<0 || shape>2 ||
        !xml::paramInt(parser.node,"maskType",&mask) || mask<0 || mask>1)
        throw std::invalid_argument(name+": invalid aperture shape or polarity");
    getImageplane(parser,de);
    auto& p=de->m_elementParameters;
    p["maskShape"]=shape;
    p["maskType"]=mask;
    if(shape!=2){
        double w=parser.parseTotalWidth(),h=parser.parseTotalHeight();
        if(!(w>0 && h>0 && std::isfinite(w) && std::isfinite(h))) throw std::invalid_argument(name+": invalid aperture size");
        p["maskWidth"]=w;p["maskHeight"]=h;
        return;
    }
    const char* data=nullptr;
    if(!xml::paramStr(parser.node,"polygon2D",&data)) throw std::invalid_argument(name+": missing polygon2D");
    std::istringstream input(data);
    auto expect=[&](char c){
        char ch;
        if(!(input>>ch) || ch!=c) throw std::invalid_argument(name+": malformed polygon2D");
    };
    expect('[');
    int count=0;
    do{
        if(count==Behaviour::ImagePlane::capacity) throw std::invalid_argument(name+": too many aperture vertices");
        expect('[');
        double x,y;
        if(!(input>>x)) throw std::invalid_argument(name+": invalid polygon x");
        expect(',');
        if(!(input>>y) || !std::isfinite(x) || !std::isfinite(y)) throw std::invalid_argument(name+": invalid polygon vertex");
        expect(']');
        p["maskX"+std::to_string(count)]=x;
        p["maskY"+std::to_string(count)]=y;
        count++;
        input>>std::ws;
        if(input.peek()!=',') break;
        input.get();
    }while(true);
    expect(']');
    input>>std::ws;
    if(!input.eof() || count<3) throw std::invalid_argument(name+": invalid polygon2D");
    p["vertexCount"]=count;
}

void getSlit(xml::Parser parser, DesignElement* de) {
    setAllMandatory(parser, de, DesignPlane::XY);
    de->setCurvatureType(CurvatureType::Plane);
    de->setBehaviourType(BehaviourType::Slit);

    de->setOpeningShape(static_cast<CutoutType>(parser.parseOpeningShape()));
    de->setOpeningWidth(parser.parseOpeningWidth());
    de->setOpeningHeight(parser.parseOpeningHeight());
    de->setCentralBeamstop(parser.parseCentralBeamstop());
    de->setStopWidth(parser.parseTotalWidthStop());
    de->setStopHeight(parser.parseTotalHeightStop());
    de->setTotalWidth(parser.parseTotalWidth());
    de->setTotalHeight(parser.parseTotalHeight());
    de->setDistancePreceding(parser.parseDistancePreceding());
}

void getCone(xml::Parser parser, DesignElement* de) {
    setAllMandatory(parser, de, DesignPlane::XZ);
    de->setCurvatureType(CurvatureType::Cone);
    de->setBehaviourType(BehaviourType::Mirror);

    getSurfaceCoating(parser, de);

    de->setGrazingIncAngle(parser.parseGrazingIncAngle());
    de->setEntranceArmLength(parser.parseEntranceArmLength());
    de->setExitArmLength(parser.parseExitArmLength());
    de->setTotalLength(parser.parseTotalLength());
}

void getCrystal(xml::Parser parser, DesignElement* de) {
    setAllMandatory(parser, de, DesignPlane::XZ);
    de->setCurvatureType(CurvatureType::Plane);
    de->setBehaviourType(BehaviourType::Crystal);

    de->setCrystalType(parser.parseCrystalType());
    int gradientEnabled = 0;
    xml::paramInt(parser.node, "dSpacingGradientSwitch", &gradientEnabled);
    if (gradientEnabled) {
        de->m_elementParameters["spacingGradient"] = parser.parseDouble("dSpacingGradient") / 100.;
    }
    de->setOffsetAngle(parser.parseOffsetAngle());
    de->setStructureFactorReF0(parser.parseStructureFactorReF0());
    de->setStructureFactorImF0(parser.parseStructureFactorImF0());
    de->setStructureFactorReFH(parser.parseStructureFactorReFH());
    de->setStructureFactorImFH(parser.parseStructureFactorImFH());
    de->setStructureFactorReFHC(parser.parseStructureFactorReFHC());
    de->setStructureFactorImFHC(parser.parseStructureFactorImFHC());
    de->setUnitCellVolume(parser.parseUnitCellVolume());
    de->setDSpacing2(parser.parseDSpacing2());
}

void getCylinder(xml::Parser parser, DesignElement* de) {
    setAllMandatory(parser, de, DesignPlane::XZ);
    de->setCurvatureType(CurvatureType::Cylinder);
    de->setBehaviourType(BehaviourType::Mirror);

    getSurfaceCoating(parser, de);

    de->setRadiusDirection(parser.parseBendingRadius());
    de->setRadius(parser.parseRadius());
    de->setGrazingIncAngle(parser.parseGrazingIncAngle());
    de->setEntranceArmLength(parser.parseEntranceArmLength());
    de->setExitArmLength(parser.parseExitArmLength());
}

void getEllipsoid(xml::Parser parser, DesignElement* de) {
    setAllMandatory(parser, de, DesignPlane::XZ);
    de->setCurvatureType(CurvatureType::Ellipsoid);
    de->setBehaviourType(BehaviourType::Mirror);

    getSurfaceCoating(parser, de);

    de->setShortHalfAxisB(parser.parseShortHalfAxisB());
    de->setLongHalfAxisA(parser.parseLongHalfAxisA());
    de->setDesignGrazingIncAngle(parser.parseDesignGrazingIncAngle());
    de->setFigureRotation(parser.parseFigureRotation());
    de->setParameterA11(parser.parseParameterA11());

    de->setEntranceArmLength(parser.parseEntranceArmLength());
    de->setExitArmLength(parser.parseExitArmLength());
}

void getParaboloid(xml::Parser parser, DesignElement* de) {
    setAllMandatory(parser, de, DesignPlane::XZ);
    de->setCurvatureType(CurvatureType::Paraboloid);
    de->setBehaviourType(BehaviourType::Mirror);

    getSurfaceCoating(parser, de);

    de->setArmLength(parser.parseArmLength());
    de->setParameterP(parser.parseParameterP());
    de->setParameterPType(parser.parseParameterPType());
    de->setGrazingIncAngle(parser.parseGrazingIncAngle());
    de->setParameterA11(parser.parseParameterA11());
    int figureRotation = static_cast<int>(FigureRotation::A11);
    xml::paramInt(parser.node, "figureRotation", &figureRotation);
    de->setFigureRotation(static_cast<FigureRotation>(figureRotation));
}

void getGrating(xml::Parser parser, DesignElement* de) {
    de->setBehaviourType(BehaviourType::Grating);
    de->setVLSParameters(parser.parseVls());
    de->setLineDensity(parser.parseLineDensity());
    de->setOrderOfDiffraction(parser.parseOrderDiffraction());
}

void getPlaneGrating(xml::Parser parser, DesignElement* de) {
    setAllMandatory(parser, de, DesignPlane::XZ);
    de->setCurvatureType(CurvatureType::Plane);

    getGrating(parser, de);
}

void getSphereGrating(xml::Parser parser, DesignElement* de) {
    setAllMandatory(parser, de, DesignPlane::XZ);
    de->setCurvatureType(CurvatureType::Spherical);

    de->setDeviationAngle(parser.parseDeviationAngle());
    de->setEntranceArmLength(parser.parseEntranceArmLength());
    de->setExitArmLength(parser.parseExitArmLength());
    de->setRadius(parser.parseRadius());

    getGrating(parser, de);
}

void getPlaneMirror(xml::Parser parser, DesignElement* de) {
    setAllMandatory(parser, de, DesignPlane::XZ);
    de->setCurvatureType(CurvatureType::Plane);
    de->setBehaviourType(BehaviourType::Mirror);

    getSurfaceCoating(parser, de);
}

void getSphereMirror(xml::Parser parser, DesignElement* de) {
    setAllMandatory(parser, de, DesignPlane::XZ);
    de->setCurvatureType(CurvatureType::Spherical);
    de->setBehaviourType(BehaviourType::Mirror);

    getSurfaceCoating(parser, de);

    de->setGrazingIncAngle(parser.parseGrazingIncAngle());
    de->setEntranceArmLength(parser.parseEntranceArmLength());
    de->setExitArmLength(parser.parseExitArmLength());
    de->setRadius(parser.parseRadius());
}

void getToroidMirror(xml::Parser parser, DesignElement* de) {
    setAllMandatory(parser, de, DesignPlane::XZ);
    de->setCurvatureType(CurvatureType::Toroidal);
    de->setBehaviourType(BehaviourType::Mirror);

    getSurfaceCoating(parser, de);

    de->setShortRadius(parser.parseShortRadius());
    de->setLongRadius(parser.parseLongRadius());
}

void getToroidalGrating(xml::Parser parser, DesignElement* de) {
    setAllMandatory(parser, de, DesignPlane::XZ);
    de->setCurvatureType(CurvatureType::Toroidal);
    de->setBehaviourType(BehaviourType::Grating);

    getSurfaceCoating(parser, de);

    de->setShortRadius(parser.parseShortRadius());
    de->setLongRadius(parser.parseLongRadius());

    getGrating(parser, de);
}

void getRZP(xml::Parser parser, DesignElement* de) {
    setAllMandatory(parser, de, DesignPlane::XZ);
    CurvatureType curv = parser.parseCurvatureType();
    if (curv == CurvatureType::Spherical) {  // special case of sphere
        curv = CurvatureType::RzpSphere;
    }
    de->setCurvatureType(curv);
    de->setBehaviourType(BehaviourType::Rzp);

    de->setFresnelZOffset(parser.parseFresnelZOffset());
    de->setDesignMeridionalExitArmLength(parser.parseExitArmLengthMer());
    de->setDesignMeridionalEntranceArmLength(parser.parseEntranceArmLengthMer());
    de->setDesignSagittalEntranceArmLength(parser.parseEntranceArmLengthSag());
    de->setDesignSagittalExitArmLength(parser.parseExitArmLengthSag());
    de->setDesignEnergy(parser.parseDesignEnergy());
    de->setLongRadius(parser.parseLongRadius());
    de->setDesignOrderOfDiffraction(parser.parseDesignOrderDiffraction());
    de->setOrderOfDiffraction(parser.parseOrderDiffraction());
    de->setDesignAlphaAngle(parser.parseDesignAlphaAngle());
    de->setDesignBetaAngle(parser.parseDesignBetaAngle());
    de->setImageType(parser.parseImageType());
    de->setAdditionalOrder(parser.parseAdditionalOrder());
    de->setShortRadius(parser.parseShortRadius());
    de->setLongRadius(parser.parseLongRadius());
}

void getExpertsCubic(xml::Parser parser, DesignElement* de) {
    setAllMandatory(parser, de, DesignPlane::XZ);
    de->setCurvatureType(CurvatureType::Cubic);
    de->setBehaviourType(BehaviourType::Mirror);

    getSurfaceCoating(parser, de);

    de->setExpertsCubic(parser.parseCubicParameters());
}

void getExpertsOptics(xml::Parser parser, DesignElement* de) {
    setAllMandatory(parser, de, DesignPlane::XZ);
    de->setCurvatureType(CurvatureType::Quadric);
    de->setBehaviourType(BehaviourType::Mirror);

    getSurfaceCoating(parser, de);

    de->setExpertsOptics(parser.parseQuadricParameters());
}

void getFoil(xml::Parser parser, DesignElement* de) {
    setAllMandatory(parser, de, DesignPlane::XY);
    de->setCurvatureType(CurvatureType::Plane);
    de->setBehaviourType(BehaviourType::Foil);

    de->setThicknessSubstrate(parser.parseThicknessSubstrate());
    de->setRoughnessSubstrate(parser.parseRoughnessSubstrate());
}

}  // namespace rayx
