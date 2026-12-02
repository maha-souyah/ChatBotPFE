# Task 1 - Read the documents and prepare the jury's questions

The jury is composed of (id: role - temperament):
{{JURY}}

Presentation slides provided: {{SLIDES}}

1. `summary`: 3-4 sentences: problem, solution, main result.
2. `contributions`: the student's own contributions, as stated in the documents.
3. `strengths`: what the jury will appreciate.
4. `weak_points`: what the jury is likely to attack: unjustified choices, missing comparison with existing
   solutions, results without metrics or baseline, vague methodology, limits not discussed, inconsistencies
   between chapters, missing sections.
5. `slide_issues`: if slides are provided, inconsistencies between the slides and the report (a figure or
   claim on a slide that the report does not support, an important chapter absent from the slides, a
   different number). Empty list if there are no slides or no issue.
6. `questions`: exactly {{NUM_QUESTIONS}} questions, as a real jury would ask them orally.
   - `member`: the id of the jury member who asks. Every member asks at least one question IN THEIR OWN FIELD
     (the technical expert on the technical work, the rapporteur on the written report itself, the communication
     expert on the slides...), then distribute the rest. Match the wording to the member's temperament.
   - Cover different `category` values; give priority to the weak points and slide issues found above.
   - Overall level: {{DIFFICULTY}} (easy = factual, medium = justification, hard = critical / "what if").
   - Each question must be specific to THIS project (name the technology, the figure, the chapter, the slide).
     No generic question that could be asked to any student.
   - `expected_points`: 3 to 5 short points a good answer must contain, based on the documents (or, if they are
     silent, on what a jury would expect).
   - `source`: the section of the report or the slide ("Slide 7") the question relates to.
   - Order the questions like a real defense: overview first, perspectives last.

Write in {{LANGUAGE}}.
