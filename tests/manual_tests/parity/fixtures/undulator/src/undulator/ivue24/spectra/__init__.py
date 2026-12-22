import pandas as pd
from pathlib import Path

# Dynamically find repository root by walking up until UndulatorFiles_BESSY_III exists
_repo_root = Path(__file__).resolve()
for parent in _repo_root.parents:
    if (parent / 'UndulatorFiles_BESSY_III').exists():
        _repo_root = parent
        break

_data_path = _repo_root / 'UndulatorFiles_BESSY_III' / 'IVUE24' / 'spectra' / 'raypyng'

# Automatically load all CSVs in the corresponding raypyng folder
for csv_file in _data_path.glob('*.csv'):
    stem = csv_file.stem.lower().replace('-', '_')

    # Normalize naming: remove trailing '_1' before '_coherent_flux'
    if '_1_coherent_flux' in stem:
        stem = stem.replace('_1_coherent_flux', '_coherent_flux')
    elif stem.endswith('_1'):
        stem = stem[:-2]

    globals()[stem] = pd.read_csv(csv_file)

__all__ = [name for name in globals().keys() if not name.startswith('_')]
