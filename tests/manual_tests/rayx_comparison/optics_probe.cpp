// Use the actual RayX material and Fresnel implementations in a standalone probe.
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <sstream>

#include "Debug/Debug.h"
#include "Material/Material.h"
#include "Material/MolecTable.h"
#include "Material/NffTable.h"
#include "Rml/Locate.h"
#include "Shader/Efficiency.h"
#include "Shader/RefractiveIndex.h"

std::filesystem::path engineRoot;

// Supply resource discovery and logging without linking the Python extension.
namespace rayx {
std::filesystem::path ResourceHandler::getResourcePath(const std::filesystem::path& path) {
    return engineRoot / path;
}
bool getDebugVerbose() { return false; }
Verb::Verb(std::string, int) {}
Verb::~Verb() {}
Warn::Warn(std::string, int) {}
Warn::~Warn() {}
Exit::Exit(const std::string&, int) {}
Exit::~Exit() { std::abort(); }
}  // namespace rayx

// Independently read the documented three-column molecular data, skipping its
// three header lines. This reference isolates the native table-layout mismatch.
rayx::complex::Complex readMoleculeReference(double energy) {
    std::ifstream file(engineRoot / "Data/MOLEC/B4C.NKM");
    std::string line;
    for (int i = 0; i < 3; ++i) {
        std::getline(file, line);
    }
    double previousEnergy = 0, previousN = 0, previousK = 0;
    while (std::getline(file, line)) {
        double rowEnergy, n, k;
        std::istringstream row(line);
        if (!(row >> rowEnergy >> n >> k)) {
            continue;
        }
        if (rowEnergy >= energy) {
            double fraction = (energy - previousEnergy) / (rowEnergy - previousEnergy);
            return {previousN + fraction * (n - previousN),
                    previousK + fraction * (k - previousK)};
        }
        previousEnergy = rowEnergy;
        previousN = n;
        previousK = k;
    }
    throw std::runtime_error("Energy is outside the molecular reference table");
}

int main(int argc, char** argv) {
    using namespace rayx;
    if (argc != 2) {
        std::cerr << "Usage: optics_probe ENGINE_ROOT\n";
        return 2;
    }
    engineRoot = argv[1];
    std::cout << std::setprecision(12);
    for (auto name : {"Ir", "Cr", "Si"}) {
        NffTable table;
        bool loaded = NffTable::load(name, &table);
        std::cout << "nff-rows," << name << "," << loaded << "," << table.m_Lines.size() << "\n";
    }
    MolecTable moleculeTable;
    MolecTable::load("B4C", &moleculeTable);
    const auto first = moleculeTable.m_Lines.at(0);
    std::cout << "molecule-first-row," << first.m_energy << "," << first.m_n << "," << first.m_k << "\n";

    std::array<bool, 133> relevant{};
    for (int atomicNumber : {14, 24, 77, 78, 94}) {
        relevant[atomicNumber - 1] = true;
    }
    auto tables = loadMaterialTables(relevant);
    for (double energy : {20., 650., 2200.}) {
        auto pt = getRefractiveIndex(energy, 78, tables.indices.data(), tables.materials.data());
        std::cout << "platinum," << energy << "," << pt.real() << "," << pt.imag() << "\n";
    }
    for (double energy : {200., 1500., 2200.}) {
        auto molecule = getRefractiveIndex(energy, 94, tables.indices.data(), tables.materials.data());
        auto si = getRefractiveIndex(energy, 14, tables.indices.data(), tables.materials.data());
        auto ir = getRefractiveIndex(energy, 77, tables.indices.data(), tables.materials.data());
        auto cr = getRefractiveIndex(energy, 24, tables.indices.data(), tables.materials.data());
        std::cout << "molecule-current," << energy << "," << molecule.real() << "," << molecule.imag() << "\n";
        std::cout << "indices," << energy << "," << si.real() << "," << si.imag() << ","
                  << ir.real() << "," << ir.imag() << "," << cr.real() << "," << cr.imag() << "\n";
        auto b4c = readMoleculeReference(energy);
        std::cout << "molecule-correct," << energy << "," << b4c.real() << "," << b4c.imag() << "\n";

        for (double grazing : {1., 2.057294702860318}) {
            for (int variant = 0; variant < 4; ++variant) {
                complex::Complex indices[5];
                double thicknesses[3];
                int layers;
                if (variant < 2) {
                    layers = 2;
                    indices[0] = {1, 0};
                    indices[1] = variant == 0 ? ir : cr;
                    indices[2] = variant == 0 ? cr : ir;
                    indices[3] = si;
                    thicknesses[0] = variant == 0 ? 30 : 6;
                    thicknesses[1] = variant == 0 ? 6 : 30;
                } else {
                    layers = 3;
                    indices[0] = {1, 0};
                    indices[1] = b4c;
                    indices[2] = variant == 2 ? ir : cr;
                    indices[3] = variant == 2 ? cr : ir;
                    indices[4] = si;
                    thicknesses[0] = .4;
                    thicknesses[1] = variant == 2 ? 30 : 6;
                    thicknesses[2] = variant == 2 ? 6 : 30;
                }
                const auto angle = complex::Complex((90 - grazing) * PI / 180, 0);
                auto reflection = computeMultilayerReflectance(
                    angle, 1239.841984332 / energy, layers, thicknesses, indices);
                std::cout << "reflectivity," << energy << "," << grazing << "," << variant << ","
                          << complex::norm(reflection.s) << "," << complex::norm(reflection.p) << "\n";
            }
        }
    }
}
