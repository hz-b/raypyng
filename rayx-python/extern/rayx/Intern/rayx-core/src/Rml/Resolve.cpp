#include "Importer.h"

#include "Material/CromerTable.h"
#include "Material/NffTable.h"
#include <algorithm>
#include <array>
#include <complex>
#include <rapidxml.hpp>
#include <cmath>
#include <fstream>
#include <iomanip>
#include <map>
#include <numbers>
#include <sstream>
#include <stdexcept>
#include <string_view>

namespace rayx {
namespace {
using Node = rapidxml::xml_node<>;
using V = glm::dvec3;
using M = glm::dmat3;
constexpr double deg = std::numbers::pi / 180;
constexpr double hc = 0.0012398419843320026; // eV mm
std::string attr(Node* n, const char* key) {
    auto a = n ? n->first_attribute(key) : nullptr;
    return a ? std::string(a->value(), a->value_size()) : "";
}
struct Object {
    std::string name, type;
    std::map<std::string,Node*> params;
    std::map<const char*,std::pair<size_t,std::string>>& edits;
    Object(Node* n, decltype(edits) e):name(attr(n,"name")),type(attr(n,"type")),edits(e) {
        for(auto p=n->first_node();p;p=p->next_sibling()){
            if(std::string_view(p->name(),p->name_size())=="param") params.emplace(attr(p,"id"),p);
            else for(auto child=p->first_node("param");child;child=child->next_sibling("param"))
                params.emplace(attr(child,"id"),child);
        }
    }
    Node* param(const char* key) const {
        auto it=params.find(key); return it==params.end()?nullptr:it->second;
    }
    double get(const char* key, double fallback=0) const {
        auto p=param(key);
        if(!p) return fallback;
        if (auto edit = edits.find(p->value()); edit != edits.end()) return std::stod(edit->second.second);
        char* end=nullptr;
        double v=std::strtod(p->value(),&end);
        if(end==p->value() || !std::isfinite(v)) throw std::invalid_argument(name+": invalid "+key);
        return v;
    }
    void write(Node* n,double v) {
        if(!n || !n->value_size()) return;
        if(!std::isfinite(v)) throw std::invalid_argument(name+": nonfinite geometry");
        std::ostringstream s; s<<std::setprecision(17)<<v;
        edits[n->value()]={n->value_size(),s.str()};
    }
    void set(const char* k,double v){write(param(k),v);}
    V vector(const char* key) const {
        auto p=param(key); V v;
        for(int i=0;i<3;i++){
            auto a=p?p->first_node(&"xyz"[i],1):nullptr;
            if(!a) throw std::invalid_argument(name+": missing "+key);
            v[i]=std::strtod(a->value(),nullptr);
        }
        return v;
    }
    void vector(const char* key,V v){
        if(auto p=param(key)) for(int i=0;i<3;i++) write(p->first_node(&"xyz"[i],1),v[i]);
    }
    void pose(V pos, M f, bool beam=false){
        vector(beam?"worldBeamPosition":"worldPosition",pos);
        vector(beam?"worldBeamXdirection":"worldXdirection",f[0]);
        vector(beam?"worldBeamYdirection":"worldYdirection",f[1]);
        vector(beam?"worldBeamZdirection":"worldZdirection",f[2]);
    }
};
M roll(double a){return {{cos(a),sin(a),0},{-sin(a),cos(a),0},{0,0,1}};}
M pitch(double a){return {{1,0,0},{0,cos(a),-sin(a)},{0,sin(a),cos(a)}};}

using Complex=std::complex<double>;
template<class Table>
Complex scattering(const char* material,double energy){
    Table table;
    if(!Table::load(material,&table)) throw std::runtime_error("Missing scattering data for "+std::string(material));
    const auto& lines=table.m_Lines;
    auto b=std::lower_bound(lines.begin(),lines.end(),energy,[](const auto& entry,double e){return entry.m_energy<e;});
    if(b==lines.end() || energy<lines.front().m_energy) throw std::invalid_argument("Energy outside scattering data");
    if(b->m_energy==energy) return {b->m_f1,b->m_f2};
    auto a=b-1;
    double f=(energy-a->m_energy)/(b->m_energy-a->m_energy);
    return {std::lerp(a->m_f1,b->m_f1,f),std::lerp(a->m_f2,b->m_f2,f)};
}

// The legacy reference uses single-precision constants in its Bragg and
// structure factor calculations. Retain their rounding when converting units.
double silicon(Object& o,double energy){
    constexpr double pi=3.141592654f;
    if(o.get("crystalType")!=1 || o.get("dSpacingGradientSwitch")!=0 || o.get("offsetAngle")!=0)
        throw std::invalid_argument(o.name+": native automatic crystal requires symmetric silicon without gradient");
    double a=o.get("latticeConstant",0.5431);
    V hkl(o.get("firstMillerIndex"),o.get("secondMillerIndex"),o.get("thirdMillerIndex"));
    double spacing=2*a/glm::length(hkl),wl=hc*1e6/energy;
    if(!(a>0 && std::isfinite(spacing) && wl>0 && wl<spacing))
        throw std::invalid_argument(o.name+": no physical Bragg reflection");
    double th=asin(wl/spacing);
    Complex f=energy>=5000?scattering<CromerTable>("SI",energy):scattering<NffTable>("si_crystal",energy);
    // Cromer-Mann neutral silicon form factor, sin(theta)/lambda in inverse angstroms.
    double s2=0.01/(spacing*spacing);
    double form=6.2915*exp(-2.4386*s2)+3.0353*exp(-32.3337*s2)+1.9891*exp(-0.6785*s2)+1.541*exp(-81.6937*s2)+1.1407;
    Complex lattice{};
    for(auto site:{V(0),V(0,.5,.5),V(.5,0,.5),V(.5,.5,0)})
        for(double offset:{0.,.25}) lattice+=std::polar(1.,2*pi*glm::dot(site+V(offset),hkl));
    Complex zero=8.*f,h=(f+form-14.)*lattice,hcpl=(f+form-14.)*std::conj(lattice);
    o.set("structureFactorReF0",zero.real()); o.set("structureFactorImF0",zero.imag());
    o.set("structureFactorReFH",h.real()); o.set("structureFactorImFH",h.imag());
    o.set("structureFactorReFHC",hcpl.real()); o.set("structureFactorImFHC",hcpl.imag());
    o.set("dSpacing2",spacing);o.set("unitCellVolume",a*a*a);
    if(abs(lattice)<1e-4) throw std::invalid_argument(o.name+": forbidden silicon reflection");
    // Match the median of the development reference's sampled sigma rocking curve.
    double gamma=2.817938e-6f*wl*wl/(pi*a*a*a);
    double scale=gamma/sin(2*th),delta=scale*zero.real(),step=scale*abs(h)/10;
    std::array<double,120> cumulative;
    double total=0;
    for(int i=0;i<120;i++){
        double d=delta+(i-59)*step;
        Complex eta=(gamma*zero-d*sin(2*(th+d)))/(gamma*sqrt(h*hcpl));
        total+=norm(eta-std::copysign(1.,eta.real())*sqrt(eta*eta-1.));
        cumulative[i]=total;
    }
    int median=std::upper_bound(cumulative.begin(),cumulative.end(),total/2)-cumulative.begin();
    double t=(th+delta+(median-59)*step)*std::numbers::pi/pi;
    o.set("braggAngle",t/deg);
    o.set("alpha1",t);o.set("beta1",t);o.set("alpha",t);o.set("beta",t);
    if(attr(o.param("grazingIncAngle"),"auto")=="T") o.set("grazingIncAngle",t/deg);
    else t=o.get("grazingIncAngle")*deg;
    if(o.type=="Cylindrical Crystal" && attr(o.param("radius"),"auto")=="T"){
        double inv=1/o.get("entranceArmLength")+1/o.get("exitArmLength");
        o.set("radius",2*(o.get("bendingRadius")==0?1/sin(t):sin(t))/inv);
    }
    return t;
}

// Arm lengths and grazing angles are the inputs for auto-sized mirrors.
// Keep explicitly specified surface dimensions independent of the scan.
void resolveMirrorSurface(Object& o, double grazing) {
    if (o.type != "Toroid" && o.type != "Ellipsoid") return;
    auto automatic = [&](const char* key) { return attr(o.param(key), "auto") == "T"; };
    if (automatic("designGrazingIncAngle")) {
        o.set("designGrazingIncAngle", grazing / deg);
    } else if (o.param("designGrazingIncAngle")) {
        grazing = o.get("designGrazingIncAngle") * deg;
    }
    const double sine = sin(grazing);
    if (o.type == "Toroid") {
        auto radius = [&](const char* key, const char* entrance, const char* exit, double factor) {
            if (!automatic(key)) return;
            const double p = o.get(entrance), q = o.get(exit);
            if (p == 0 || q == 0 || sine == 0 || p == -q)
                throw std::invalid_argument(o.name + ": undefined automatic toroid radius");
            o.set(key, 2 * factor / (1 / p + 1 / q));
        };
        radius("longRadius", "entranceArmLengthMer", "exitArmLengthMer", 1 / sine);
        radius("shortRadius", "entranceArmLengthSag", "exitArmLengthSag", sine);
    } else if (automatic("longHalfAxisA") || automatic("shortHalfAxisB")) {
        const double p = o.get("entranceArmLength"), q = o.get("exitArmLength");
        if (!(p > 0 && q > 0 && sine > 0))
            throw std::invalid_argument(o.name + ": invalid automatic ellipsoid dimensions");
        if (automatic("longHalfAxisA")) o.set("longHalfAxisA", (p + q) / 2);
        // Avoid cancellation in a^2 - c^2 for near-collimated beams.
        if (automatic("shortHalfAxisB")) o.set("shortHalfAxisB", sqrt(p * q) * sine);
    }
}

struct Beam {
    V pos;
    M axes;
    double energy;

    void sx700(Object& mirror,Object& g){
        const double q=hc*g.get("lineDensity")*g.get("orderDiffraction")/energy;
        double ga,gb;
        if(attr(g.param("cFactor"),"enabled")=="F" || !g.param("cFactor")){
            double half=(180-g.get("deviationAngle"))*deg/2;
            double offset=asin(q/(2*sin(half)));
            ga=half-offset; gb=half+offset;
            g.set("cFactor",sin(gb)/sin(ga));
        }else{
            double c=g.get("cFactor"),a=(c-1)*(c+1),cq=c*q;
            if(c<=0 || a*q<=0) throw std::invalid_argument(g.name+": incompatible cFactor and diffraction order");
            double t=q/a-cq*cq/(fabs(a)*(hypot(a,cq)+fabs(a)));
            ga=2*asin(sqrt(t/2)); gb=2*asin(sqrt((t+q)/2));
        }
        if(!(ga>0 && gb>0 && ga+gb<std::numbers::pi/2))
            throw std::invalid_argument(g.name+": invalid grazing incidence at "+std::to_string(energy)+" eV");
        double psi=g.get("premirrorMountPsi0")*deg, theta=(ga+gb+psi)/2;
        double az=(g.get("azimuthalAngle")-180)*deg;
        M plane=axes*roll(az);
        double length=g.get("pimpaleX0"),height=g.get("pimpaleY0");
        // Solve for the rotation axis and surface offset. At each of the
        // three design angles the ray must pass through the grating centre.
        M rows; V rhs;
        for(int i=0;i<3;i++){
            double t=mirror.get(("pimpaleAlpha"+std::to_string(i+1)).c_str(),i+1)*deg;
            rows[i]=V(sin(2*t),2*cos(t)*cos(t),-2*cos(t));
            rhs[i]=height*cos(2*t);
        }
        if(fabs(glm::determinant(rows))<1e-14 || !(theta>0 && theta<std::numbers::pi/4))
            throw std::invalid_argument(mirror.name+": invalid SX700 pivot angles");
        V pivot=glm::inverse(glm::transpose(rows))*rhs;
        double shift=mirror.get("premirrorShiftZ");
        double hit=length-pivot.x+(pivot.z-pivot.y*cos(theta))/sin(theta);
        double drift=hypot(length-hit,height);
        M surface=plane*pitch(theta);
        mirror.pose(pos+plane*V(0,pivot.y,length-pivot.x)+surface*V(0,-pivot.z,shift),surface);
        V intercept=pos+axes[2]*hit;
        M outgoing=plane*pitch(2*theta);
        mirror.pose(intercept,outgoing*roll(-az),true);
        mirror.set("distancePreceding",hit); mirror.set("distancePremirrorGrating",drift);
        mirror.set("grazingIncAngle",theta/deg); mirror.set("azimuthalAngle",az/deg);
        mirror.set("alpha1",theta); mirror.set("beta1",theta);
        pos=intercept+outgoing[2]*drift;
        g.pose(pos,plane*pitch(gb+psi)*roll(std::numbers::pi));
        axes=plane*pitch(psi)*roll(-az);
        g.pose(pos,axes,true);
        g.set("distancePreceding",drift);g.set("alpha",90-ga/deg);g.set("beta",gb/deg-90);
        g.set("azimuthalAlpha",90-ga/deg);g.set("azimuthalBeta",gb/deg-90);
        g.set("grazingAlpha",ga/deg);g.set("grazingBeta",gb/deg);
        g.set("grazingDeviationAngle",(ga+gb)/deg);g.set("deviationAngle",180-(ga+gb)/deg);
        g.set("calculatedPhotonEnergy",energy);g.set("designEnergyMounting",energy);
    }
    void place(Object& o){
        bool screen=o.type=="ImagePlane" || o.type=="ImagePlaneBundle";
        double distance=screen?o.get("distanceImagePlane",o.get("currentPosition")):o.get("distancePreceding");
        double a=o.get("azimuthalAngle")*deg;
        double t=o.get("grazingIncAngle")*deg;
        if(o.type=="Crystal" || o.type=="Cylindrical Crystal") t=silicon(o,energy);
        resolveMirrorSurface(o, t);
        M frame=axes*roll(a)*pitch(t);
        V hit=pos+axes[2]*distance;
        V center=hit;
        if(o.get("alignmentError",1)==0){
            center+=frame*V(o.get("translationXerror"),o.get("translationYerror"),o.get("translationZerror"));
        }
        o.pose(center,frame);
        if(!screen){
            pos=hit;
            axes=axes*roll(a)*pitch(2*t)*roll(-a);
        }
        o.pose(pos,axes,true);
    }
};
} // namespace

std::string resolveRml(const std::filesystem::path& path){
    std::ifstream in(path,std::ios::binary);
    if(!in) throw std::invalid_argument("Cannot open "+path.string());
    std::string text((std::istreambuf_iterator<char>(in)),{});
    return resolveText(std::move(text));
}

std::string resolveText(std::string text, const Parameters& updates){
    rapidxml::xml_document<> doc;
    doc.parse<rapidxml::parse_non_destructive>(text.data());
    auto lab=doc.first_node("lab");
    auto line=lab?lab->first_node("beamline"):nullptr;
    if(!line || line->first_node("group")) throw std::invalid_argument("Expected an ungrouped beamline");
    std::map<const char*,std::pair<size_t,std::string>> edits;
    std::vector<Object> objects;
    for(auto n=line->first_node("object");n;n=n->next_sibling("object")) objects.emplace_back(n,edits);
    if(objects.empty()) throw std::invalid_argument("No RML objects");
    for (const auto& [id, value] : updates) {
        auto& [name,key] = id;
        Node* param = nullptr;
        for (auto& obj : objects) if (obj.name == name) {
            if (param) throw std::invalid_argument("Ambiguous object " + name);
            param = obj.param(key.c_str());
        }
        if (!param || !param->value_size() || param->first_node("x"))
            throw std::invalid_argument("Unknown scalar parameter " + name + "." + key);
        if (!std::isfinite(value)) throw std::invalid_argument("Invalid value for " + key);
        objects.front().write(param, value);
    }
    auto& source=objects.front();
    Beam beam{source.vector("worldPosition"),{source.vector("worldXdirection"),source.vector("worldYdirection"),source.vector("worldZdirection")},source.get("photonEnergy")};
    if (!(beam.energy > 0)) throw std::invalid_argument("Expected positive photonEnergy");
    for(size_t i=1;i<objects.size();i++){
        auto& o=objects[i];
        if(o.type=="Plane Mirror" && o.get("systemMount")==1){
            if(i+1==objects.size() || objects[i+1].type!="Plane Grating") throw std::invalid_argument(o.name+": missing grating");
            beam.sx700(o,objects[++i]);
        }else beam.place(o);
    }
    // Preserve all unmodified XML verbatim, including unknown extension fields.
    std::string output;
    size_t cursor=0;
    for(const auto& [where,change]:edits){
        size_t offset=where-text.data();
        output.append(text,cursor,offset-cursor);
        output+=change.second;
        cursor=offset+change.first;
    }
    return output.append(text,cursor);
}
} // namespace rayx
