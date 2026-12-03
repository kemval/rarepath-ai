from cli import display_report, format_confidence


def test_format_confidence_accepts_numbers_and_labels():
    assert format_confidence(0.85) == "85%"
    assert format_confidence("High") == "High"
    assert format_confidence(None) == "N/A"


def test_display_report_shows_diagnoses_and_warnings(capsys):
    display_report({
        'potential_diagnoses': [
            {'name': "Ehlers-Danlos Syndrome", 'confidence': "High"},
            {'name': "Marfan Syndrome", 'confidence': 0.4},
        ],
        '_warnings': {'trials_failed': True},
    })

    out = capsys.readouterr().out
    assert "Ehlers-Danlos Syndrome" in out
    assert "Confidence: High" in out
    assert "Confidence: 40%" in out
    assert "Clinical trials search failed" in out
