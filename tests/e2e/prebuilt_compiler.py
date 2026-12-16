"""Run the compiler with prebuilt runtime objects: ``<object directory> <sigilc arguments...>``.

Compiling the C runtime took most of the time of each native test. The shipped
compiler keeps building it from source, which ``test_example_programs.py`` covers.
"""

import sys
from pathlib import Path

from src import main


if __name__ == "__main__":
    objects = Path(sys.argv.pop(1))
    main.runtime_inputs = lambda: [str((objects / source).with_suffix(".o")) for source in main.RUNTIME_SOURCES]
    sys.exit(main.main())
