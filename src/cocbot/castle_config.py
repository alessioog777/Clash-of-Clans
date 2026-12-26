"""The ``[castle]`` section of the configuration: asking the clan for reinforcements."""

from dataclasses import dataclass

from cocbot.apprentice_config import SectionReader


@dataclass(frozen=True)
class CastleConfig:
    # `cocbot run` asks only when this is true.
    enabled: bool
    # From one request to the next look, and after a look that found no free request.
    interval_s: int
    retry_s: int


def parse_castle(section: SectionReader) -> CastleConfig:
    return CastleConfig(
        enabled=section.boolean("enabled"),
        interval_s=section.integer("interval_s", 60, 86400),
        retry_s=section.integer("retry_s", 60, 86400),
    )
