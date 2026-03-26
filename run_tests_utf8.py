import pytest
import sys
import io

# Force stdout/stderr to UTF-8
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')

if __name__ == "__main__":
    exit_code = pytest.main(["tests/", "-v"])
    sys.exit(exit_code)
