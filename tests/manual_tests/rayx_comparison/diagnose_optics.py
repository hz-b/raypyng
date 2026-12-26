"""Compile native RayX optics probes and isolate the missing NFF-row defect.

Requires clang++ with C++23 support and the populated local RayX source copy.
The counterfactual changes a temporary copy of NffTable.cpp only.
"""
import argparse
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--engine-root', type=Path,
                        default=Path(__file__).resolve().parents[3] / 'rayx-python/extern/rayx')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root = args.engine_root.resolve()
    src = root / 'Intern/rayx-core/src'
    material = src / 'Material'
    args.output.mkdir(parents=True, exist_ok=True)
    nff = (material / 'NffTable.cpp').read_text()
    marker = '    }\n\n    out->m_element'
    if nff.count(marker) != 1:
        raise ValueError('NffTable.cpp differs from the investigated layout')
    with tempfile.TemporaryDirectory(prefix='rayx-optics-probe-') as temporary:
        build = Path(temporary)
        fixed = build / 'NffTable.cpp'
        fixed.write_text(nff.replace(marker, '        out->m_Lines.push_back(e);\n' + marker))
        variants = [('current', material / 'NffTable.cpp')]
        if 'out->m_Lines.push_back(e)' not in nff:
            variants = [('original', material / 'NffTable.cpp'), ('nff-row-fix', fixed)]
        else:
            variants.append(('henke', material / 'NffTable.cpp'))
        for variant, implementation in variants:
            executable = build / variant
            command = ['clang++', '-std=c++23', '-DGLM_FORCE_XYZW_ONLY']
            if variant == 'henke':
                command.append('-DRAYX_PREFER_HENKE')
            for include in [root / 'Extern/rapidxml-1.13', root / 'Extern/glm/glm', src, material]:
                command.extend(['-I', str(include)])
            command.extend([str(Path(__file__).with_name('optics_probe.cpp')), str(implementation)])
            command.extend(str(material / f'{name}.cpp') for name in
                           ['Material', 'PalikTable', 'CromerTable', 'MolecTable'])
            command.extend([str(src / 'Shader/RefractiveIndex.cpp'), '-o', str(executable)])
            subprocess.run(command, check=True)
            result = subprocess.run([str(executable), str(root)], check=True,
                                    capture_output=True, text=True)
            (args.output / f'{variant}.csv').write_text(result.stdout)
            print(f'{variant}: {args.output / (variant + ".csv")}')


if __name__ == '__main__':
    main()
