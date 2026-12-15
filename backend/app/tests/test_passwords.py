from app.services.passwords import hash_password, verify_password


def test_password_hash_is_salted_and_verifies_without_plaintext_storage() -> None:
    password = "long local test password"
    first_hash = hash_password(password)
    second_hash = hash_password(password)

    assert first_hash != password
    assert first_hash != second_hash
    assert verify_password(first_hash, password)
    assert not verify_password(first_hash, "incorrect password")
    assert not verify_password("not-a-valid-hash", password)
