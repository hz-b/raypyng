"""Summarize detector transmission and width parity from check_fixed_parity.py."""
import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd
from raypyng.postprocessing import PostProcess


def histogram_fwhm(counts, edges):
    centers = (edges[1:] + edges[:-1]) / 2
    above = np.flatnonzero(counts > counts.max() / 2)
    return centers[above[-1]] - centers[above[0]] if len(above) >= 2 else np.nan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root = args.output
    pp = PostProcess()
    transmission = []
    widths = []
    per_repeat = []
    distributions = {}
    rng = np.random.default_rng(20261218)
    for case in ['coated', 'ideal_mirrors']:
        directory = root / case
        manifests = {engine: json.loads((directory / f'{engine}_manifest.json').read_text())
                     for engine in ['ray-ui', 'rayx']}
        reference, candidate = manifests['ray-ui'], manifests['rayx']
        if reference['energies'] != candidate['energies'] or reference['repeats'] != candidate['repeats']:
            raise ValueError('Reference and candidate scan definitions differ')
        if reference['grating_efficiency'] or candidate['grating_efficiency']:
            raise ValueError('This comparison requires disabled grating efficiency')
        for point, energy in enumerate(reference['energies']):
            frames = {}
            source_fluxes = {}
            for engine, manifest in manifests.items():
                collected = []
                fluxes = []
                for repeat in range(manifest['repeats']):
                    round_dir = directory / f'RAYPy_Simulation_{engine}' / f'round_{repeat}'
                    frame = pd.read_csv(round_dir / f'{point}_DetectorAtFocus-RawRaysOutgoing.csv',
                                        sep='\t', skiprows=1, comment='#')
                    if frame.columns.duplicated().any():
                        raise ValueError('Duplicate detector columns')
                    for field in ['EN', 'OX', 'OY']:
                        if not np.isfinite(frame[f'DetectorAtFocus_{field}']).all():
                            raise ValueError('Non-finite detector data')
                    frame['weight'] = frame.get('DetectorAtFocus_W', 1.0)
                    if not np.isfinite(frame.weight).all() or (frame.weight < 0).any():
                        raise ValueError('Invalid intensity weights')
                    tree = ET.parse(round_dir / f'{point}_{engine}.rml')
                    fluxes.append(float(tree.find(".//param[@id='photonFlux']").text))
                    collected.append(frame)
                    per_repeat.append(dict(case=case, energy=energy, engine=engine, repeat=repeat,
                                           count=len(frame), effective_count=frame.weight.sum(),
                                           bandwidth=pp._extract_fwhm(frame.DetectorAtFocus_EN.to_numpy()),
                                           horizontal=pp._extract_fwhm(frame.DetectorAtFocus_OX.to_numpy()),
                                           vertical=pp._extract_fwhm(frame.DetectorAtFocus_OY.to_numpy())))
                frames[engine] = pd.concat(collected, ignore_index=True)
                source_fluxes[engine] = float(np.mean(fluxes))
            if not np.isclose(source_fluxes['ray-ui'], source_fluxes['rayx'], rtol=1e-6):
                raise ValueError('Source photon flux differs between engines')
            stats = {}
            for engine, frame in frames.items():
                manifest = manifests[engine]
                n = manifest['rays'] * manifest['repeats']
                total = frame.weight.sum()
                probability = total / n
                variance = (np.square(frame.weight).sum() - total * total / n) / (n * (n - 1))
                stats[engine] = dict(count=len(frame), p=probability, variance=variance,
                                     flux=probability * source_fluxes[engine])
            a, b = stats['ray-ui'], stats['rayx']
            ratio = b['p'] / a['p']
            se = ratio * np.sqrt(a['variance'] / a['p']**2 + b['variance'] / b['p']**2)
            transmission.append(dict(case=case, energy=energy, rayui_count=a['count'], rayx_count=b['count'],
                                     rayui_transmission=a['p'], rayx_transmission=b['p'],
                                     rayui_flux=a['flux'], rayx_flux=b['flux'], ratio=ratio,
                                     ratio_low=ratio-1.96*se, ratio_high=ratio+1.96*se))
            a, b = frames['ray-ui'], frames['rayx']
            for metric, field in [('bandwidth_eV', 'EN'), ('horizontal_mm', 'OX'), ('vertical_mm', 'OY')]:
                x = a[f'DetectorAtFocus_{field}'].to_numpy()
                y = b[f'DetectorAtFocus_{field}'].to_numpy()
                w = b.weight.to_numpy()
                mean = np.average(y, weights=w)
                sigma = np.sqrt(np.average((y-mean)**2, weights=w))
                sample_size = min(len(x), len(y), 5000)
                ratios = []
                for _ in range(300):
                    xr = rng.choice(x, sample_size, replace=True)
                    yr = rng.choice(y, sample_size, replace=True, p=w/w.sum())
                    ratios.append(np.std(yr)/np.std(xr))
                edges = np.linspace(min(x.min(), y.min()), max(x.max(), y.max()), 81)
                reference_hist = np.histogram(x, bins=edges)[0]
                candidate_hist = np.histogram(y, bins=edges, weights=w)[0]
                reference_fwhm = histogram_fwhm(reference_hist, edges)
                candidate_fwhm = histogram_fwhm(candidate_hist, edges)
                effective_n = max(1, int(w.sum()**2 / np.square(w).sum()))
                fwhm_ratios = []
                for _ in range(300):
                    reference_boot = rng.multinomial(len(x), reference_hist / reference_hist.sum())
                    candidate_boot = rng.multinomial(effective_n, candidate_hist / candidate_hist.sum())
                    fwhm_ratios.append(histogram_fwhm(candidate_boot, edges) / histogram_fwhm(reference_boot, edges))
                widths.append(dict(common_rayui_fwhm=reference_fwhm, common_rayx_fwhm=candidate_fwhm,
                                   common_fwhm_ratio=candidate_fwhm/reference_fwhm,
                                   common_ratio_low=np.nanpercentile(fwhm_ratios, 2.5),
                                   common_ratio_high=np.nanpercentile(fwhm_ratios, 97.5),
                                   case=case, energy=energy, metric=metric,
                                   rayui_fwhm=pp._extract_fwhm(x), rayx_fwhm=pp._extract_fwhm(y),
                                   rayui_sigma=np.std(x), rayx_sigma=np.std(y), rayx_weighted_sigma=sigma,
                                   weighted_sigma_ratio=sigma/np.std(x),
                                   ratio_low=np.percentile(ratios, 2.5), ratio_high=np.percentile(ratios, 97.5)))
                distributions[case, energy, metric] = (x, y, w)
    pd.DataFrame(transmission).to_csv(root / 'transmission.csv', index=False)
    pd.DataFrame(widths).to_csv(root / 'widths.csv', index=False)
    pd.DataFrame(per_repeat).to_csv(root / 'per_repeat.csv', index=False)
    print(pd.DataFrame(transmission).to_string(index=False), flush=True)
    print(pd.DataFrame(widths).to_string(index=False), flush=True)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(2, 3, figsize=(13, 7), layout='constrained')
    for row, case in enumerate(['coated', 'ideal_mirrors']):
        for col, (metric, label) in enumerate([('bandwidth_eV', 'Energy offset (eV)'),
                                             ('horizontal_mm', 'Horizontal position (mm)'),
                                             ('vertical_mm', 'Vertical position (mm)')]):
            x, y, w = distributions[case, 1500., metric]
            offset = 1500 if col == 0 else 0
            edges = np.linspace(min(x.min(), y.min())-offset, max(x.max(), y.max())-offset, 51)
            ax = axes[row, col]
            ax.hist(x-offset, bins=edges, density=True, histtype='step', label='RAY-UI', linewidth=1.5)
            ax.hist(y-offset, bins=edges, weights=w, density=True, histtype='step', label='RayX intensity weighted', linewidth=1.5)
            ax.set(xlabel=label, ylabel='Probability density', title=f'{case.replace("_", " ")} — 1500 eV')
            ax.legend(fontsize=8)
    fig.savefig(root / 'detector_parity.png', dpi=150)


if __name__ == '__main__':
    main()
