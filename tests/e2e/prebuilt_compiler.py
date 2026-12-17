"""Run the compiler with prebuilt runtime objects: ``<object directory> <sigilc arguments...>``.

The native test suite shares one runtime across its separate build directories.
``test_example_programs.py`` covers the shipped compiler's own runtime builds.
"""

import sys
from pathlib import Path

from src import main


if __name__ == "__main__":
    objects = Path(sys.argv.pop(1))
    main.runtime_inputs = lambda: [str((objects / source).with_suffix(".o")) for source in main.RUNTIME_SOURCES]
    sys.exit(main.main())
