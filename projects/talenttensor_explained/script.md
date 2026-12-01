# How TalentTensor Works
English narration for the ten-minute SutraMotion explainer.

## How TalentTensor Works

Imagine a recruiter looking for a backend engineer. A résumé contains Python. That could mean the candidate built production services, finished a course, or added it to a long skills list. The surrounding sentence tells us what the keyword alone cannot.

TalentTensor is a small language model built for that kind of recruiting work. We will follow a fictional brief, see what the model is designed to return, and look at why the recruiter still needs to read the evidence.

## The jobs it was built for

TalentTensor handles résumé extraction and candidate-to-job relevance. Extraction produces structured fields. Relevance takes a brief and a résumé together and returns a score for that particular match.

These are different questions. Extraction asks what information the document contains. Relevance asks whether that information is useful for this particular role. You can extract an employer and dates perfectly and still have very little evidence that the person worked on the kind of systems the role requires.

## What the recruiter asks for

Our fictional team wants a candidate who has built Python services, maintained a production API, and worked with a relational database. The team should agree on what that means. Owning a service is different from contributing a small change.

A clear brief gives the recruiter a basis for reviewing the model's ordering. It also makes disagreements easier to explain. If the team wants design responsibility and operational experience, put those requirements in the brief instead of expecting the model to infer them.

## Evidence in context

A fictional candidate says they maintained a Python service, added endpoints to an application, and worked on database queries. The service suggests hands-on backend work. The endpoints and queries add context for the API and database requirements.

Now compare that with a résumé that lists Python, APIs, and databases but does not describe a project. It may belong to an excellent candidate. The document simply supplies less detail. A model can help a reviewer find that distinction. It cannot fill the gap with evidence the candidate never provided.

## Missing versus negative evidence

A missing detail is unknown. Suppose a résumé says the candidate supported a service. Did they design features or handle incidents? The wording could mean several things. A recruiter can ask for clarification.

This matters when a requirement is strict. Evidence that something happened, evidence that it did not happen, and a document that says nothing about it are different cases. A relevance score can serve as a signal to inspect the file. It should not turn silence into a negative decision.

## How extraction works

Run the same résumé through extraction. Job titles, employers, dates, and projects can appear in different formats. This task turns the text into a structured profile in JSON so the fields can be inspected and reused.

A field can be wrong even when the output looks tidy. A company name might be assigned to the wrong job, or a date might be associated with the wrong title. The structured profile is useful as a working copy. Keep the source document alongside it so a reviewer can check what the model actually read.

## How text enters the model

The tokenizer splits text into pieces called tokens. A piece could be a familiar word, part of a word, or punctuation. The colored pieces in the animation illustrate the idea.

Each token maps to an identifier and then to a learned vector. A vector gives the transformer something it can compute with. Task markers also tell the model what job it is being asked to do. The extraction task expects a profile to generate. The relevance task asks for evidence about a pair of documents.

## Inside the transformer

TalentTensor is a decoder-only transformer with about 347 million parameters. Attention allows a token to use earlier information. That helps when a skill's meaning depends on the role or project around it.

The exported configuration has 30 layers. 25 use a sliding window, and 5 use global attention. The local layers handle nearby context. The global layers connect evidence across longer spans, such as a requirement in the brief and a project discussed later in the résumé.

## How much text can fit

The exported context limit is 65,536 tokens. Context includes the task instructions, brief, and résumé. A longer window can hold evidence from different parts of a document.

The size of that window does not tell us how well the model uses every part of it. A long job description can bury the core requirement under boilerplate. A long résumé might describe relevant work briefly and unrelated work in detail. Evaluating those cases tells us more than quoting the context limit alone.

## What training teaches it

Training starts with text and a prediction. The model guesses what comes next. The training process measures the error and updates the weights. Repetition builds a foundation in language patterns.

The project later extended the context and tuned the model for extraction and relevance. Task-specific training teaches it to respond to inputs shaped like the ones we just saw. A model can improve at a task while still failing on unusual examples. Evaluation needs to look at the kinds of mistakes that matter in the real workflow.

## A relevance score in practice

For relevance, the exported workflow reads the model scores for the relevant and not-relevant outputs at the answer position. Their difference can be mapped to a relevance score. The model can return that signal without generating a paragraph.

The score depends on the brief as well as the résumé. A person with backend API experience might match an API role and be less relevant to a role that requires low-level device work. The score can help someone decide what to open first. It does not tell us how well a person will perform in the job.

## What a written reason can miss

An explanation can sound confident while adding a detail. Suppose a résumé says someone maintained a service, and an explanation says they led the database redesign. The résumé did not make that claim.

A useful review workflow points people to the passage behind the claim. If a reviewer cannot find it, the explanation needs to be corrected or dropped. That distinction matters whether the model returns a low score, a high score, or an impressive-sounding justification.

## What the evaluation measured

The export describes testing on held-out examples using language-model judge labels. Separate examples can show whether patterns carry over. The labels still determine what counts as a correct answer.

Agreement with judges is evidence about a specific evaluation method. It does not tell us how often experienced recruiters agree with the results, how the tool affects people in practice, or whether the evaluation covered every kind of role. A strong next check is a separate review by domain experts using clear criteria.

## Where it needs extra review

The documented hard cases include borderline matches, short résumés, long templated briefs, and exclusions. A model may notice familiar keywords while missing the condition that changes their meaning.

Build a test set that reflects what reviewers actually see. Include roles that are uncommon, documents that use different formats, and examples that make humans disagree. Record whether a miss comes from extraction, a poor brief, or the scoring step. That makes the next iteration much easier to diagnose.

## Privacy and fairness in the workflow

Résumés contain personal information. Limit the data to what the task needs, restrict access to originals, and handle outputs as potentially sensitive. Placeholders in part of the training data do not guarantee the model cannot reproduce text.

The documentation also indicates that a fairness audit has not yet been done. A team should evaluate errors across relevant groups and across résumé styles, decide who can correct bad outputs, and give reviewers a clear way to flag cases. An overall metric alone cannot answer those questions.

## A sensible first workflow

A practical sequence starts with a focused brief. Parse the documents and preserve the originals. Use the score to organize review. Show the source passage so reviewers can check the model's interpretation and record their own rationale.

Start with a review-only pilot. Compare the model's results with human review on the same cases. Look closely at the disagreements, especially candidates the model would otherwise place out of sight. The goal is to make useful evidence easier to find while keeping people responsible for hiring decisions.

## What comes next

Can recruiters agree on the evidence that matters? Does extraction hold up across document styles? Does scoring help on unfamiliar briefs? Those questions guide the next model and workflow changes.

A sensible evaluation separates tasks. Check extraction field by field. Check relevance against independently reviewed examples. Investigate differences across groups and document formats. That makes it possible to see whether a problem belongs in the model, the data collection, or the workflow around it.

## Back to the hiring brief

Back at the fictional role, we started with a keyword. We extracted structured fields and compared a résumé with the brief. The result went to a person who could check the evidence.

That is what TalentTensor is designed to do. It makes candidate information easier to inspect and helps organize a recruiting review. The score is useful when its source is visible, its limits are understood, and a person can challenge it. The hiring decision stays with the people doing the review.
