from app.core.config import Settings, get_settings


def test_application_name():
    settings = Settings(
        _env_file=None,
        app_name="WorkSphere AI",
    )

    assert settings.app_name == "WorkSphere AI"


def test_application_port():
    settings = Settings(
        _env_file=None,
        app_port=8000,
    )

    assert settings.app_port == 8000


def test_debug_configuration():
    settings = Settings(
        _env_file=None,
        debug=False,
    )

    assert settings.debug is False


def test_settings_are_cached():
    assert get_settings() is get_settings()
