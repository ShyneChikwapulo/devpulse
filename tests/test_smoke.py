import devpulse


def test_package_exposes_version() -> None:
    assert devpulse.__version__ == "0.0.0"
