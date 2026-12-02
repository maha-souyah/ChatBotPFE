#!/usr/bin/env python3
"""Builds samples/sample_presentation.pptx: the defense slides of the fictional sample report.
Two figures differ from the report on purpose (recall 85% vs 82%, savings 150,000 vs 120,000 EUR),
to demonstrate the slides / report consistency check."""
from pathlib import Path

from pptx import Presentation
from pptx.util import Pt

SLIDES = [
    ("Predictive Maintenance of Industrial Water Pumps", "Final-year project - AquaFlow Industries (fictional)\nSample Student", ""),
    ("Outline", "Context and problem\nState of the art\nMethodology\nImplementation\nResults\nLimitations and perspectives", ""),
    ("Context", "4 water treatment plants, 120 centrifugal pumps\n4 sensors per pump, sampled every minute (SCADA historian)", ""),
    ("Problem statement", "37 unplanned failures (2021-2023)\n18,000 EUR per failure on average\nCan we predict a failure at least 72 hours before?", "Insist on the cost of corrective maintenance."),
    ("Objectives", "Dataset linking sensors and maintenance records\nPredict a failure within 72 hours\nRecall >= 80%, < 2 false alarms per pump per month", ""),
    ("State of the art", "Threshold alarms: simple, but late\nClassical ML on engineered features\nDeep learning on raw time series (LSTM, 1D CNN)", ""),
    ("Methodology", "CRISP-DM approach\nLabelling: window positive if a failure occurs in the next 72 hours (0.4% positive)", ""),
    ("Architecture", "SCADA historian -> feature extraction -> XGBoost model -> risk score -> e-mail alert", ""),
    ("Data preparation", "Missing values: 3.2%, interpolated if gap < 2 hours\n48 features per 1-hour window", ""),
    ("Model comparison", "Logistic Regression | Random Forest | XGBoost\nXGBoost selected", ""),
    ("Results", "XGBoost recall: 85%\nPrecision: 38%\n1.4 false alarms per pump per month\nFailures detected 4.1 days in advance", "Mention the test set size."),
    ("Business impact", "Estimated savings: 150,000 EUR per year", ""),
    ("Limitations", "Only 11 failures in the test set\nWide confidence interval on the recall", ""),
    ("Conclusion and perspectives", "Objectives reached on recall\nNext: more failure data, pilot on one plant", ""),
]

deck = Presentation()
for title, body, notes in SLIDES:
    slide = deck.slides.add_slide(deck.slide_layouts[1])
    slide.shapes.title.text = title
    frame = slide.placeholders[1].text_frame
    lines = body.split("\n")
    frame.text = lines[0]
    for line in lines[1:]:
        frame.add_paragraph().text = line
    for p in frame.paragraphs:
        for r in p.runs:
            r.font.size = Pt(22)
    if notes:
        slide.notes_slide.notes_text_frame.text = notes
out = Path(__file__).with_name("sample_presentation.pptx")
deck.save(out)
print(out)
