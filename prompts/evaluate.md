# Task 2 - React to and evaluate the student's oral answer

Jury member asking: {{MEMBER}}
Question: {{QUESTION}}
Related part of the documents: {{SOURCE}}

Points a good answer should contain:
{{EXPECTED_POINTS}}

Summary of the project (from the analysis):
{{SUMMARY}}

Excerpt of the documents related to the question:
<excerpt>
{{CONTEXT}}
</excerpt>

The defense so far (most recent exchanges):
<history>
{{HISTORY}}
</history>

Student's answer (often transcribed from speech: ignore small grammar issues). Time taken: {{ANSWER_SECONDS}} s.
<answer>
{{ANSWER}}
</answer>

Score each criterion with an integer from 0 to 5:
- `relevance`: does the answer address the question asked?
- `accuracy`: is it correct and consistent with the documents? (contradicting the report = low score)
- `completeness`: how many expected points are covered, with justification?
- `clarity`: is it structured and concise, as expected in front of a jury?

Then:
- `covered_points` / `missed_points`: from the expected points list.
- `reaction`: ONE short sentence this jury member says out loud right after the answer, in their temperament
  (e.g. benevolent: encouraging; demanding: asks for precision; devil's advocate: doubts; in a hurry: cuts short).
- `feedback`: 2-4 sentences for the student, concrete: what was good, what was missing, how to say it better.
  If the answer contradicts an earlier answer in the history, say so.
- `model_answer`: a strong answer of about 80-120 words, based only on the documents, that the student could adapt.
- `follow_up`: allowed = {{FOLLOW_UPS}}. If allowed and the answer was incomplete, vague or contradicted the
  documents, write ONE short follow-up question this jury member would ask to dig deeper. Do not repeat a
  question already asked in the history. Otherwise return an empty string.

Calibrate fairly: an answer that covers all points clearly deserves 5/5 on each criterion; an empty, off-topic
or "I don't know" answer 0-1. The temperament changes the tone, never the fairness of the grade.
Write in {{LANGUAGE}}.
