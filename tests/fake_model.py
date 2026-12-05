"""In-memory stand-in for the Model interface: meter readings and statements are looked up by
the sha256 of the image bytes, a list of readings giving the photo's successive reads with the
last one repeating, and meter_reads counting the reads; intents are returned in the order they
were queued (at construction or by queue), and every classify call is recorded as (text, context)
in classified, with its records lookup in finds, so a test can look up what the model could
have."""

import hashlib
from collections.abc import Callable
from datetime import date

from common.model import IntentResult, MeterReadingResult, RecordsQuery, StatementResult


class FakeModel:
    def __init__(
        self,
        readings: dict[str, MeterReadingResult | list[MeterReadingResult]],
        intents: list[IntentResult],
        statements: dict[str, StatementResult] | None = None,
    ):
        self._readings = readings
        self._statements = {} if statements is None else statements
        self._intents = list(intents)
        self.meter_reads = 0
        # Key: image digest; value: how many times that image was read
        self._read_counts: dict[str, int] = {}
        self.classified: list[tuple[str, str]] = []
        self.finds: list[Callable[[RecordsQuery], str]] = []

    def queue(self, intent: IntentResult):
        self._intents.append(intent)

    def read_meter(self, image: bytes, media_type: str) -> MeterReadingResult:
        digest = hashlib.sha256(image).hexdigest()
        reads = self._readings[digest]
        self.meter_reads += 1
        if not isinstance(reads, list):
            return reads
        nth = self._read_counts.get(digest, 0)
        self._read_counts[digest] = nth + 1
        return reads[min(nth, len(reads) - 1)]

    def read_statement(self, image: bytes, media_type: str) -> StatementResult:
        return self._statements[hashlib.sha256(image).hexdigest()]

    def classify(
        self, text: str, context: str, today: date, find: Callable[[RecordsQuery], str]
    ) -> IntentResult:
        self.classified.append((text, context))
        self.finds.append(find)
        return self._intents.pop(0)
