import pytest

from app.config import (
    BACKEND_DIR,
    CKKSProfileName,
    TransactionCKKSSettings,
)

def test_from_env_parses_profile_flags_and_resolves_key_store_path() -> None:
    settings = TransactionCKKSSettings.from_env(
        {
            "CKKS_PROFILE": "b",
            "CKKS_CURRENCY_DECIMALS": "0",
            "CKKS_ENABLE_TOTALS": "OFF",
            "CKKS_ENABLE_ANALYTICS": "yes",
            "CKKS_KEY_STORE_PATH": "custom/keys",
        }
    )
    assert settings.active_profile.name is CKKSProfileName.PROFILE_B
    assert settings.fallback_profile.name is CKKSProfileName.PROFILE_A
    assert settings.currency_precision_decimals == 0
    assert settings.enable_encrypted_totals is False
    assert settings.enable_encrypted_analytics is True
    assert settings.key_store_path == (BACKEND_DIR / "custom/keys").resolve()

@pytest.mark.parametrize(
    ("environment", "error"),
    [
        ({"CKKS_PROFILE": "unknown"}, "CKKS_PROFILE"),
        ({"CKKS_CURRENCY_DECIMALS": "-1"}, "CKKS_CURRENCY_DECIMALS"),
        ({"CKKS_ENABLE_TOTALS": "sometimes"}, "CKKS_ENABLE_TOTALS"),
        ({"CKKS_KEY_STORE_PATH": " "}, "CKKS_KEY_STORE_PATH"),
    ],
)
def test_from_env_rejects_invalid_values(
    environment: dict[str, str], error: str
) -> None:
    with pytest.raises(ValueError, match=error):
        TransactionCKKSSettings.from_env(environment)