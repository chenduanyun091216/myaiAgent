"""Preset avatar identifiers shared by WiChat UI API and user defaults."""
import secrets


AVATAR_PRESETS = tuple(
    f"{style}_{index:02d}"
    for style, count in (("portrait", 8), ("realistic", 16), ("cartoon", 16), ("head", 30))
    for index in range(1, count + 1)
)


def random_avatar_preset():
    return secrets.choice(AVATAR_PRESETS)
