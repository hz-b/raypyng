#include "Importer.h"

#include <cstring>
#include <fstream>
#include <cmath>
#include <memory>
#include <rapidxml.hpp>
#include <sstream>
#include <string>

#include "Beamline/Beamline.h"
#include "Debug/Debug.h"
#include "Debug/Instrumentor.h"
#include "Design/DesignElement.h"
#include "DesignElementWriter.h"
#include "DesignSourceWriter.h"
#include "Element/Element.h"
#include "Rml/xml.h"

using rayx::ElementType;

void parseElement(rayx::xml::Parser parser, rayx::DesignElement* de) {
    switch (parser.type()) {
        case ElementType::Aperture:
            getAperture(parser, de);
            break;
        case ElementType::ImagePlane:
            getImageplane(parser, de);
            break;
        case ElementType::ConeMirror:
            getCone(parser, de);
            break;
        case ElementType::CylindricalCrystal:
            getCrystal(parser, de);
            de->setCurvatureType(rayx::CurvatureType::Cylinder);
            de->setRadiusDirection(parser.parseBendingRadius());
            de->setRadius(parser.parseRadius());
            de->setGrazingIncAngle(parser.parseGrazingIncAngle());
            de->setEntranceArmLength(parser.parseEntranceArmLength());
            de->setExitArmLength(parser.parseExitArmLength());
            break;
        case ElementType::Crystal:
            getCrystal(parser, de);
            break;
        case ElementType::CylinderMirror:
            getCylinder(parser, de);
            break;
        case ElementType::EllipsoidMirror:
            getEllipsoid(parser, de);
            break;
        case ElementType::ExpertsMirror:
            getExpertsOptics(parser, de);
            break;
        case ElementType::Foil:
            getFoil(parser, de);
            break;
        case ElementType::ParaboloidMirror:
            getParaboloid(parser, de);
            break;
        case ElementType::PlaneGrating:
            getPlaneGrating(parser, de);
            break;
        case ElementType::PlaneMirror:
            getPlaneMirror(parser, de);
            break;
        case ElementType::ReflectionZoneplate:
            getRZP(parser, de);
            break;
        case ElementType::Slit:
            getSlit(parser, de);
            break;
        case ElementType::SphereGrating:
            getSphereGrating(parser, de);
            break;
        case ElementType::Sphere:
        case ElementType::SphereMirror:
            getSphereMirror(parser, de);
            break;
        case ElementType::ToroidMirror:
            getToroidMirror(parser, de);
            break;
        case ElementType::ToroidGrating:
            getToroidalGrating(parser, de);
            break;
        default:
            RAYX_LOG << "Could not classify beamline object with Name: " << parser.name()
                     << "; Type: " << static_cast<int>(parser.type());  // TODO: write type as string not enum id
            break;
    }
}

namespace rayx {

void addBeamlineObjectFromXML(rapidxml::xml_node<>* node, Group& group, std::filesystem::path filepath) {
    rayx::xml::Parser parser(node, filepath);
    ElementType type = parser.type();

    std::unique_ptr<DesignSource> ds = std::make_unique<DesignSource>();
    ds->m_elementParameters          = Map();

    std::unique_ptr<DesignElement> de = std::make_unique<DesignElement>();
    de->m_elementParameters           = Map();

    bool isSource = true;
    switch (type) {
        case ElementType::PointSource:
            setPointSource(parser, ds.get());
            break;
        case ElementType::MatrixSource:
            setMatrixSource(parser, ds.get());
            break;
        case ElementType::DipoleSource:
            setDipoleSource(parser, ds.get());
            break;
        case ElementType::PixelSource:
            setPixelSource(parser, ds.get());
            break;
        case ElementType::CircleSource:
            setCircleSource(parser, ds.get());
            break;
        case ElementType::SimpleUndulatorSource:
            setSimpleUndulatorSource(parser, ds.get());
            break;
        default:
            isSource = false;
            break;
    }

    // TODO: could likely be made nicer
    if (isSource) {
        group.addChild(std::move(ds));
    } else {
        parseElement(parser, de.get());
        group.addChild(std::move(de));
    }
}

// `collection` is an xml object, over whose children-objects we want to
// iterate in order to add them to the beamline.
// `collection` may either be a <beamline> or a <group>.
// the group-context represents the stack of groups within which we currently are.
// Whenever we look into a group, this group has to be pushed onto the group context stack. And when we are done, it will be popped again.
void handleObjectCollection(rapidxml::xml_node<>* collection, Group& group, const std::filesystem::path& filepath) {
    // Iterating through XML objects
    for (rapidxml::xml_node<>* object = collection->first_node(); object; object = object->next_sibling()) {
        if (strcmp(object->name(), "object") == 0) {
            addBeamlineObjectFromXML(object, group, filepath);
        } else if (strcmp(object->name(), "group") == 0) {
            auto groupOpt = xml::parseGroup(object);
            if (!groupOpt) { RAYX_EXIT << "parseGroup failed!"; }
            std::unique_ptr<Group> nestedGroup = std::make_unique<Group>(std::move(*groupOpt));

            // Recursively parse all objects from within the group.
            handleObjectCollection(object, *nestedGroup, filepath);
            group.addChild(std::move(nestedGroup));
        } else if (strcmp(object->name(), "param") != 0) {
            RAYX_EXIT << "received weird object->name(): " << object->name();
        }
    }
}

// This is the central function to load RML files.
Beamline importBeamline(const std::filesystem::path& filepath) {
    RAYX_PROFILE_FUNCTION_STDOUT();
    std::ifstream in(filepath, std::ios::binary);
    return importText({std::istreambuf_iterator<char>(in), {}}, filepath);
}

Beamline importText(std::string text, const std::filesystem::path& filepath) {
    rapidxml::xml_document<> doc;
    doc.parse<0>(text.data());
    auto lab = doc.first_node("lab");
    if (!lab || !lab->first_node("version") || !lab->first_node("beamline"))
        throw std::invalid_argument("Invalid RML file: " + filepath.string());

    RAYX_VERB << "RML Version: " << doc.first_node("lab")->first_node("version")->value();
    rapidxml::xml_node<>* xml_beamline = doc.first_node("lab")->first_node("beamline");

    // Flatten Development chapters only in the parser's disposable DOM.
    // The session keeps the original layout for subsequent edits and export.
    using Node = rapidxml::xml_node<>;
    Node* rays = nullptr;
    if (auto tracing = lab->first_node("tracing")) {
        for (auto p = tracing->first_node("param"); p; p = p->next_sibling("param")) {
            auto id = p->first_attribute("id");
            if (id && std::string_view(id->value()) == "numberRays") rays = p;
        }
    }
    auto flatten = [&](auto&& recurse, Node* parent) -> void {
        for (auto obj = parent->first_node(); obj; obj = obj->next_sibling()) {
            if (std::string_view(obj->name()) == "group") recurse(recurse, obj);
            if (std::string_view(obj->name()) != "object") continue;
            bool source = obj->first_node("opticalSourceProperties") != nullptr;
            for (auto section = obj->first_node(); section; section = section->next_sibling()) {
                if (std::string_view(section->name()) == "param") continue;
                while (auto param = section->first_node("param")) {
                    section->remove_node(param);
                    obj->append_node(param);
                }
            }
            if (source && rays) obj->prepend_node(doc.clone_node(rays));
        }
    };
    flatten(flatten, xml_beamline);
    Group root;

    // go through all objects of the file, and parse them.
    // The group context stores the set of group in which the algorithm currently "is".
    // For each group we call handleObjectCollection recursively, and push the group onto the group context stack.
    handleObjectCollection(xml_beamline, root, filepath);

    return root;
}


GeometrySession::GeometrySession(const std::filesystem::path& path, const std::string& mode)
    : origin(std::filesystem::absolute(path)), automatic(mode == "auto"), manual(mode == "manual") {
    if (!automatic && !manual && mode != "legacy") throw std::invalid_argument("Expected legacy, manual or auto geometry");
    std::ifstream file(origin, std::ios::binary);
    if (!file) throw std::invalid_argument("Cannot open " + origin.string());
    authored.assign(std::istreambuf_iterator<char>(file), {});
    resolved = automatic ? resolveText(authored) : authored;
    line = importText(resolved, origin);
    initial = !automatic;
    if (automatic) last = observe();
}

Parameters GeometrySession::observe() const {
    Parameters values;
    for (auto src : line.getSources()) {
        if (src->m_elementParameters.hasKey("energy")) values[{src->getName(), "photonEnergy"}] = src->getEnergy();
        values[{src->getName(), "numberRays"}] = src->getNumberOfRays();
    }
    for (auto el : line.getElements()) {
        auto name = el->getName();
        auto has = [&](const char* key) { return el->m_elementParameters.hasKey(key); };
        if (has("lineDensity")) values[{name,"lineDensity"}] = el->getLineDensity();
        if (has("distancePreceding")) values[{name,"distancePreceding"}] = el->getDistancePreceding();
        if (has("grazingIncAngle")) values[{name,"grazingIncAngle"}] = el->getGrazingIncAngle().toDeg().deg;
        if (has("AzimuthalAngle")) values[{name,"azimuthalAngle"}] = el->getAzimuthalAngle().toDeg().deg;
        if (has("OrderDiffraction")) values[{name,"orderDiffraction"}] = el->getOrderOfDiffraction();
        if (has("entranceArmLength")) values[{name,"entranceArmLength"}] = el->getEntranceArmLength();
        if (has("exitArmLength")) values[{name,"exitArmLength"}] = el->getExitArmLength();
    }
    return values;
}

void GeometrySession::collect() {
    if (!automatic) return;
    auto current = observe();
    for (const auto& [key, value] : current) {
        if (last.contains(key) && value != last.at(key)) pending[key] = value;
    }
    last = std::move(current);
}

void GeometrySession::setEnergy(double value) {
    if (line.numSources() != 1) throw std::invalid_argument("Expected one photon source");
    setParameter(line.getSources().front()->getName(), "photonEnergy", value);
}

void GeometrySession::setParameter(const std::string& name, const std::string& key, double value) {
    if (manual) throw std::invalid_argument("Automatic setter disabled in manual geometry mode");
    if (!std::isfinite(value) || (key == "photonEnergy" && value <= 0))
        throw std::invalid_argument("Invalid " + key);
    if (key == "numberRays" && (value < 1 || value > 2147483647 || value != std::trunc(value)))
        throw std::invalid_argument("Expected a positive integer ray count");
    if (!automatic) { last = observe(); automatic = true; }
    collect();
    auto id = std::make_pair(name, key);
    if (!initial && !pending.contains(id) && last.contains(id) && last.at(id) == value) return;
    pending[id] = value;
}

bool GeometrySession::dirty() {
    collect();
    return automatic && (initial || !pending.empty());
}

void GeometrySession::update() {
    if (!dirty()) return;
    auto candidate = inputs;
    for (const auto& [key,value] : pending) candidate[key] = value;
    auto text = resolveText(authored, candidate);
    auto next = importText(text, origin);
    // Keep references held by Python alive. Only numeric edits are allowed,
    // so the tree topology and parent pointers remain unchanged.
    for (size_t i = 0; i < line.numObjects(); ++i) {
        auto dst = line.findNodeByObjectId(i);
        auto src = next.findNodeByObjectId(i);
        if (src->isSource()) *static_cast<DesignSource*>(dst) = std::move(*static_cast<DesignSource*>(src));
        else *static_cast<DesignElement*>(dst) = std::move(*static_cast<DesignElement*>(src));
    }
    resolved = std::move(text);
    inputs = std::move(candidate);
    pending.clear();
    last = observe();
    initial = false;
}

}  // namespace rayx
