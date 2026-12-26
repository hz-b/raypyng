#pragma once

#include <filesystem>
#include <map>

#include "Beamline/Beamline.h"
#include "Core.h"

namespace rayx {

// This is the central point where the beamline is loaded from an RML file.
// Any future plans for other formats, will *not* use this Importer. It's intended for XML.
RAYX_API std::string resolveRml(const std::filesystem::path&);
RAYX_API Beamline importBeamline(const std::filesystem::path&);

using Parameters = std::map<std::pair<std::string, std::string>, double>;
RAYX_API std::string resolveText(std::string text, const Parameters& updates = {});
RAYX_API Beamline importText(std::string text, const std::filesystem::path& origin);

// Keep authored values separate from calculated poses. A failed edit never
// replaces the last valid optics, and must be fixed before another trace.
class RAYX_API GeometrySession {
    std::filesystem::path origin;
    std::string authored, resolved;
    Parameters inputs, pending, last;
    Parameters observe() const;
    void collect();
    bool automatic = false;
    bool manual = false;
    bool initial = true;

  public:
    Beamline line;
    GeometrySession(const std::filesystem::path& path, const std::string& mode);
    void setEnergy(double energy);
    void setParameter(const std::string& name, const std::string& key, double value);
    bool dirty();
    std::string mode() const { return automatic ? "auto" : manual ? "manual" : "legacy"; }
    void update();
    const std::string& rml() { update(); return resolved; }
};

}  // namespace rayx
