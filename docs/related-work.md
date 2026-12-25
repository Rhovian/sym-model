# Research behind the Sym experiments

> I skipped toast but drank tea.

A model can find *toast* and *tea* and still suggest the wrong breakfast.
Only tea belongs in the draft. Sym has to make that distinction on a phone.
The studies below test parts of that problem. The
[decision log](evidence.md#decision-log) records which ideas we plan to try.

## What do people put in a note?

[Hussain et al. (2021)][diaries] wrote 30 fictional caregiver notes covering
15 days for one child. With clinical guidance they could include rare cases
at low cost. A fictional journal lets us vary the day's events while keeping
the writer's habits and shorthand consistent. Sym reads one note at a time.
Keeping a whole series in one split prevents a model from learning a test
writer's habits during training.

In a [follow-up study][parents], 24 parents contributed 87 notes, 78 of them
dictated. Sixteen contained typing or transcription errors. The extractor
sometimes read *water* as a medication because it matched a drug ingredient.
The study left negation untested.

[Silva and Epstein (2021)][food] counted 1,008 food logs from 15 people.
Among descriptive inputs, 28.9% grouped several foods and 8.2% described
one dish by its ingredients. A sandwich and a side salad call for a different
answer from a sandwich described by its fillings. [Korpusik and Glass
(2017)][speech] collected spoken meal descriptions separately after starting
with written ones. We should distinguish typed entries, speech transcripts,
and text written to imitate speech.

## When should a mention become a draft?

[Sarker and Gonzalez-Hernandez (2017)][intake] asked whether a post mentioning
a drug gave definite, possible, or no evidence of personal use. Sym needs that
distinction for each occurrence. [Wu et al. (2014)][negation] found that
negation detection transferred poorly across four clinical text collections.
For Sym, that makes journal entries especially useful for testing negation.

Two tests follow from [contrast sets][contrast] and [CheckList][checklist].
Change *skipped* to *ate* in the opening example and both items should appear.
Add *this morning* and the decision should stay the same. In both cases,
check the [exact words and offsets](annotation.md) in the edited note.

## Can generated notes predict performance on human writing?

The answer depends on the test set. [Li et al. (2021)][histories] had
experts label 500 generated clinical histories. Models trained on those
histories and on human writing scored within 0.02 F1 of each other on
two external collections. F1 combines precision and recall.

[Ioanovici et al. (2025), tables 1–4][reports] found a different pattern
in Romanian colonoscopy reports. A model trained only on generated reports
scored 0.99 F1 on 20 generated reports and 0.33 on 20 real reports. Mixed
training led on the pooled test. On real reports alone, human-only and mixed
training both scored about 0.90.

[Jiang et al. (2025)][diversity] also found that different language models
often gave similar answers to open-ended prompts. For Sym, count recurring
phrases and templates across generators. Report errors separately by source.
Whether a note is difficult is something we can measure.

## How small could a tagger be?

[LiteMuL, table VIII][mobile] reports a 2.39 MB tagger averaging 17 ms
on a Galaxy Note8. The authors used short sequences and general language
tasks. A compact tagger is worth investigating alongside the
[current candidates](screening.md). Its ability to avoid false drafts and its
[cost on long notes](https://github.com/Rhovian/sym-model/issues/25)
remain open questions.

[diaries]: https://pmc.ncbi.nlm.nih.gov/articles/PMC8480545/
[parents]: https://formative.jmir.org/2023/1/e43014/
[food]: https://depstein.net/assets/pubs/lsilva_dis21.pdf
[speech]: https://sls.csail.mit.edu/archives/root/publications/2017/ASLP17_Korpusik.pdf
[intake]: https://healthlanguageprocessing.org/wp-content/uploads/2017/10/sharedtaskoverview.pdf
[negation]: https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0112774
[contrast]: https://aclanthology.org/2020.findings-emnlp.117/
[checklist]: https://aclanthology.org/2020.acl-main.442/
[histories]: https://pmc.ncbi.nlm.nih.gov/articles/PMC8449609/
[reports]: https://pmc.ncbi.nlm.nih.gov/articles/PMC12387308/
[diversity]: https://arxiv.org/abs/2510.22954
[mobile]: https://arxiv.org/pdf/2101.03024
