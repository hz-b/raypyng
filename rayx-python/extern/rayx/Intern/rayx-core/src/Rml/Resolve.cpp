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
struct Atom {
    const char* symbol;
    int z;
    std::array<double,9> coefficients; // neutral-atom Cromer-Mann a1,b1,...,a4,b4,c
};
constexpr Atom Be{"Be",4,{1.5919,43.6427,1.1278,1.8623,.5391,103.483,.7029,.542,.0385}};
constexpr Atom C{"C",6,{2.31,20.8439,1.02,10.2075,1.5886,.5687,.865,51.6512,.2156}};
constexpr Atom O{"O",8,{3.0485,13.2771,2.2868,5.7011,1.5463,.3239,.867,32.9089,.2508}};
constexpr Atom Al{"Al",13,{6.4202,3.0387,1.9002,.7426,1.5936,31.5472,1.9646,85.0886,1.1151}};
constexpr Atom Si{"Si",14,{6.2915,2.4386,3.0353,32.3337,1.9891,.6785,1.541,81.6937,1.1407}};
constexpr Atom Ge{"Ge",32,{16.0816,2.8509,6.3747,.2516,3.7068,11.4468,3.683,54.7625,2.1313}};
constexpr Atom In{"In",49,{19.1624,.5476,18.5596,6.3776,4.2948,25.8499,2.0396,92.8029,4.9391}};
constexpr Atom Sb{"Sb",51,{19.6418,5.3034,19.0455,.4607,5.0371,27.9074,2.6827,75.2825,4.5909}};

double crystalAngle(Object& o,double energy){
    constexpr double pi=3.141592654f;
    struct Cell { const char* name; double a,c; const Atom *first,*second; };
    static constexpr Cell cells[] = {
        {"Si",.5431,.5431,&Si,&Si}, {"Ge",.5657,.5657,&Ge,&Ge},
        {"SiC",.43596,.43596,&Si,&C}, {"InSb",.6478,.6478,&In,&Sb},
        {"SiO2",.4913,.5405,nullptr,nullptr}, {"BERYL",.92088,.91896,nullptr,nullptr},
        {"C",.35668,.35668,&C,&C}
    };
    const int type = o.get("crystalType");
    if (type<1 || type>7) throw std::invalid_argument(o.name+": unknown crystal type");
    auto [name,a,c,first,second] = cells[type-1];
    if (auto n=o.param("crystalMaterial"); n && n->value_size()) o.edits[n->value()]={n->value_size(),name};
    o.set("latticeConstant",a);
    o.set("latticeConstantSecond",c);
    o.set("latticeStructure",type==5 ? 2 : type==6 ? 3 : 1);
    V hkl(o.get("firstMillerIndex"),o.get("secondMillerIndex"),o.get("thirdMillerIndex"));
    double spacing=2*a/glm::length(hkl),wl=hc*1e6/energy;
    double volume = a*a*a;
    if (!first) {
        double x=hkl.x, y=hkl.y, z=hkl.z;
        spacing=2/sqrt(double(4.f/3.f)*(x*x+x*y+y*y)/(a*a)+z*z/(c*c));
        volume=sqrt(3.)/2*a*a*c;
    }
    if (attr(o.param("dSpacing2"),"auto")=="F") spacing=o.get("dSpacing2");
    if(!(std::isfinite(spacing) && wl>0 && wl<spacing))
        throw std::invalid_argument(o.name+": no physical Bragg reflection");
    double th=asin(wl/spacing);
    double s2=0.01/(spacing*spacing);
    Complex zero{},h{},hcpl{};
    auto atoms = [&](const Atom& atom, const std::vector<V>& sites) {
        Complex f=energy>=5000?scattering<CromerTable>(atom.symbol,energy)
                              :scattering<NffTable>(atom.z==14?"si_crystal":atom.symbol,energy);
        auto& coeff=atom.coefficients;
        double form=0;
        for (int i=0;i<8;i+=2) form+=coeff[i]*exp(-coeff[i+1]*s2);
        form+=coeff[8];
        Complex lattice{};
        for (V site:sites) lattice+=std::polar(1.,2*pi*glm::dot(site,hkl));
        zero+=double(sites.size())*f;
        h+=(f+form-double(atom.z))*lattice;
        hcpl+=(f+form-double(atom.z))*std::conj(lattice);
    };
    if (first) {
        std::vector<V> left,right;
        for (V site:{V(0),V(0,.5,.5),V(.5,0,.5),V(.5,.5,0)}) {
            left.push_back(site);
            if (first==second) left.push_back(site+V(.25));
            else right.push_back(site+V(.25));
        }
        atoms(*first,left);
        if (!right.empty()) atoms(*second,right);
    } else if (type==5) {
        atoms(Si,{{.5299,.5299,.6666667},{.4701,0,.3333333},{0,.4701,1}});
        atoms(O,{{.4136,.2676,.452433},{-.146,-.4136,.7857667},{.7324,.146,.1191},
                 {.146,-.2676,.2142333},{.5864,-.146,.547566},{.2676,.4136,-.1191}});
    } else {
        std::vector<V> al,be,si,oxygen;
        for (double z:{.25,.75}) {
            al.emplace_back(.3333,.6666,z);
            al.emplace_back(.6666,.3333,z);
            for (V site:{V(.5,0,z),V(0,.5,z),V(.5,.5,z)}) be.push_back(site);
        }
        auto orbit = [](std::vector<V>& sites, double x,double y,double z) {
            for (double sign:{1.,-1.}) for (V point:{V(sign*x,sign*y,z),V(sign*y,sign*x,z+.5)}) {
                for (int i=0;i<3;i++) {
                    sites.push_back(point);
                    point=V(-point.y,point.x-point.y,point.z);
                }
            }
        };
        orbit(si,.388,.116,0);
        orbit(oxygen,.311,.237,0);
        orbit(oxygen,.499,.146,.145);
        orbit(oxygen,.499,.146,-.145);
        atoms(Al,al); atoms(Be,be); atoms(Si,si); atoms(O,oxygen);
    }
    o.set("structureFactorReF0",zero.real()); o.set("structureFactorImF0",zero.imag());
    o.set("structureFactorReFH",h.real()); o.set("structureFactorImFH",h.imag());
    o.set("structureFactorReFHC",hcpl.real()); o.set("structureFactorImFHC",hcpl.imag());
    o.set("dSpacing2",spacing);o.set("unitCellVolume",volume);
    if(abs(h)<1e-4 || abs(hcpl)<1e-4) throw std::invalid_argument(o.name+": forbidden crystal reflection");
    // Match the median of the development reference's sampled sigma rocking curve.
    double gamma=2.817938e-6f*wl*wl/(pi*volume);
    double offset=o.get("offsetAngle")*pi/180;
    if (abs(offset)>=th) throw std::invalid_argument(o.name+": invalid Bragg asymmetry");
    double b=sin(th-offset)/sin(th+offset);
    double scale=gamma/sin(2*th),delta=scale*zero.real()*(1+1/b)/2,step=scale*abs(h)/sqrt(b)/10;
    std::array<double,120> cumulative;
    double total=0;
    for(int i=0;i<120;i++){
        double d=delta+(i-59)*step;
        Complex eta=(gamma*zero*((1+b)/2)-b*d*sin(2*(th+d)))/(gamma*sqrt(b)*sqrt(h*hcpl));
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

    // Both individual gratings and external SX700 pairs use the same
    // in-plane grating equation. Angles below are grazing angles in radians.
    std::pair<double,double> angles(Object& g) {
        const int movement = g.get("elementMovement", g.get("gratingMount",
            attr(g.param("cFactor"),"enabled")=="F" || !g.param("cFactor") ? 0 : 3));
        double design = energy;
        const double q=hc*g.get("lineDensity")*g.get("orderDiffraction")/energy;
        double ga,gb;
        if (movement == 1) {
            ga = (90 - g.get("alpha")) * deg;
            gb = acos(cos(ga) - q);
        } else if (movement == 4) {
            double blaze = g.get("blazeAngle") * deg;
            double mid = asin(q / (2 * sin(blaze)));
            ga = mid - blaze;
            gb = mid + blaze;
        } else if (movement == 5) {
            ga = (90 - g.get("alpha")) * deg;
            gb = (90 + g.get("beta")) * deg;
            if (q != 0) design = q * energy / (cos(ga) - cos(gb));
        } else if (movement == 0) {
            double half=(180-g.get("deviationAngle"))*deg/2;
            double offset=asin(q/(2*sin(half)));
            ga=half-offset; gb=half+offset;
        } else if (movement == 2 || movement == 3) {
            double c=g.get("cFactor"),a=(c-1)*(c+1),cq=c*q;
            if(c<=0 || a*q<=0) throw std::invalid_argument(g.name+": incompatible cFactor and diffraction order");
            double t=q/a-cq*cq/(fabs(a)*(hypot(a,cq)+fabs(a)));
            ga=2*asin(sqrt(t/2)); gb=2*asin(sqrt((t+q)/2));
        } else throw std::invalid_argument(g.name + ": unsupported grating movement");
        if(!(ga>0 && gb>0 && ga+gb<std::numbers::pi && std::isfinite(design) && design>0))
            throw std::invalid_argument(g.name+": invalid grazing incidence at "+std::to_string(energy)+" eV");
        if (movement != 2 && movement != 3) g.set("cFactor",sin(gb)/sin(ga));
        g.set("alpha",90-ga/deg);g.set("beta",gb/deg-90);
        g.set("azimuthalAlpha",90-ga/deg);g.set("azimuthalBeta",gb/deg-90);
        g.set("grazingAlpha",ga/deg);g.set("grazingBeta",gb/deg);
        g.set("grazingDeviationAngle",(ga+gb)/deg);g.set("deviationAngle",180-(ga+gb)/deg);
        g.set("calculatedPhotonEnergy",design);g.set("designEnergyMounting",design);
        return {ga,gb};
    }

    void sx700(Object& mirror,Object& g){
        auto [ga,gb] = angles(g);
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
        g.set("distancePreceding",drift);
    }
    void place(Object& o){
        bool screen=o.type=="ImagePlane" || o.type=="ImagePlaneBundle";
        double distance=screen?o.get("distanceImagePlane",o.get("currentPosition")):o.get("distancePreceding");
        double a=o.get("azimuthalAngle")*deg;
        double t=o.get("grazingIncAngle")*deg;
        if (o.type == "Plane Grating" || o.type == "Spherical Grating" || o.type == "Toroidal Grating") {
            auto [ga,gb] = angles(o);
            pos += axes[2] * distance;
            const M plane = axes * roll(a);
            o.pose(pos, plane * pitch(ga));
            axes = plane * pitch(ga+gb) * roll(-a);
            o.pose(pos, axes, true);
            return;
        }
        if(o.type=="Crystal" || o.type=="Cylindrical Crystal") t=crystalAngle(o,energy);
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
    if (!line) throw std::invalid_argument("Expected a beamline");
    std::map<const char*,std::pair<size_t,std::string>> edits;
    std::vector<Object> objects;
    // Group transforms are applied by the native scene graph at compile
    // time. Keep calculated element poses in the authored local frame.
    std::vector<Node*> parents;
    auto collect = [&](auto&& recurse, Node* parent) -> void {
        for (auto n=parent->first_node(); n; n=n->next_sibling()) {
            const std::string_view kind(n->name(),n->name_size());
            if (kind=="object") {
                objects.emplace_back(n,edits);
                parents.push_back(parent);
            } else if (kind=="group") recurse(recurse,n);
        }
    };
    collect(collect,line);
    if(objects.empty()) throw std::invalid_argument("No RML objects");
    if (auto tracing = lab->first_node("tracing")) {
        for (auto p = tracing->first_node("param"); p; p = p->next_sibling("param"))
            if (attr(p, "id") == "numberRays") objects.front().params["numberRays"] = p;
    }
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
            if (parents[i] != parents[i+1]) throw std::invalid_argument(o.name+": split SX700 group");
            auto& g = objects[i+1];
            if (g.get("elementMovement") == 2 || g.get("systemMount",1)==0) beam.place(o);
            else { beam.sx700(o,g); ++i; }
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
