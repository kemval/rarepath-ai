from agents.symptom_aggregator import with_follow_up_answers


def test_answers_are_appended_as_questions_and_answers():
    text = with_follow_up_answers("Joint pain.", {
        "Since when?": "  Three years ",
        "Family history?": "",
        "Bruising?": "Yes",
    })

    assert text == "Joint pain.\n\nFollow-up answers:\nQ: Since when?\nA: Three years\nQ: Bruising?\nA: Yes"


def test_no_answers_leave_the_description_unchanged():
    assert with_follow_up_answers("Joint pain.", {"Since when?": "   "}) == "Joint pain."
