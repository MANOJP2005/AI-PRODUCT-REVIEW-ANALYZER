import os
import tempfile

_test_dir = tempfile.mkdtemp(prefix="nexamart_pytest_")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_test_dir, "pytest_shop.db")
