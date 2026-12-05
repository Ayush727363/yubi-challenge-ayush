# How to submit (Ayush)

Deadline: **Sunday 6 Dec 2026, 17:00 IST**. Aim to be done by 16:30. After you submit, do not push again.

Everything the graders need is in the repository itself; this folder only holds what you paste into forms and
messages, and the order to do things in.

## What the coordinator needs (from the Yubi PDF)

| Item | Value |
|---|---|
| Candidate full name | Ayush Dwivedi |
| College roll number | 23BCE1539 |
| Problem statement identifier and title | Problem 4 – AI Voice Agent Safety & Invariant Verification |
| Public GitHub repository URL | https://github.com/Ayush727363/yubi-challenge-ayush |
| Frozen target commit SHA | the full SHA of commit C1 (see step 4) |

The form fields "Assignment Github link" and "Brief about the problem statement" are in `FORM_ANSWERS.md`.
The message to the coordinator is in `COORDINATOR_MESSAGE.md`.

## Step by step

1. **Check the repository is public.** GitHub → Ayush727363/yubi-challenge-ayush → Settings → General → Danger Zone →
   Change visibility → Public. (Or keep it private and add the reviewer handles the coordinator gives you as
   collaborators.)
2. **Check your details** in `SUBMISSION.md`: name, "VIT | 23BCE1539" (write "VIT Chennai" or "VIT Vellore" if you
   prefer the campus), repository link.
3. **Optional but recommended:** on a fast network run the cold-start timing once:

   ```
   CONFIRM=yes make timed-clean-run
   ```

   It clears all Docker build cache on the machine, then builds and runs from scratch. `reports/timing.json`
   should show under 180 s. If it is slow, it is the network (packages are downloaded once).
4. **Freeze.** The commit called C1 is the code you submit. The commit after it (C2) only writes C1's SHA into
   `SUBMISSION.md`. If you change anything after this README was written, redo both:

   ```
   git add -A
   git commit -m "c1: final submission"
   git rev-parse HEAD
   ```

   Copy that SHA into the `**Target Commit Hash:**` line of `SUBMISSION.md`, then:

   ```
   git commit -am "c2: record submitted commit"
   git push origin main
   ```

   Submit **C1's full SHA** (the one written in SUBMISSION.md). C2 only adds that line, so the graders check out
   exactly the code you meant.
5. **Verify from GitHub**, not from your folder: open the repository page, check the latest commit is C2, and that
   `SUBMISSION.md` shows the SHA.
6. **Submit**: fill the form with `FORM_ANSWERS.md`, and send `COORDINATOR_MESSAGE.md` to your campus coordinator.
7. **Stop.** No more pushes to `main` after 17:00.

## Before the interview

- Read `SUBMISSION.md`, `docs/DEFENSE_PREP.md` (25 questions, 5 live rule changes) and `docs/BLIND_RESULTS.md`.
- Rehearse `DEMO_SCRIPT.md` twice with `make demo`.
- Know the honest weak spots: blind set numbers are worse than test; the M1 classifier helps on dev and hurts on unseen
  phrasing; a truly cold build depends on the network.
