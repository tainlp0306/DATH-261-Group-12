# Test Report and Advanced-Component Evaluation

This document summarizes the recorded validation of LingoSphere and the evaluation of its two advanced components.

## 1. Test strategy

The project uses several complementary levels of testing:

- Django automated tests for business rules, API behavior, input validation, and authorization.
- Frontend lint and production build checks for code quality and compilation errors.
- Playwright end-to-end testing for a principal learner workflow.
- Manual browser checks for interface behavior that is not fully covered by automation: https://github.com/tainlp0306/DATH-261-Group-12/blob/main/LMS_FEATURE_CHECKLIST.md
- Synthetic-data evaluation for Learning Analytics and Early Warning.

## 2. Recorded automated test results

| Scope | Validation | Recorded result |
|---|---|---|
| Django system check | `python manage.py check` | Completed without reported errors. |
| Migration consistency | `python manage.py makemigrations --check --dry-run` | No missing migrations were reported. |
| Full backend suite | `python manage.py test lms_core` | 61 tests passed in an in-memory SQLite run. This run was not performed on PostgreSQL. |
| PostgreSQL checklist run | Full backend suite in Docker Compose with PostgreSQL | 36 tests passed in the recorded checklist run. |
| Analytics tests | `lms_core.tests_analytics` | 21 tests passed in a focused run. |
| Practice and advanced-component tests | Practice API and Advanced Components test groups | 12 tests passed in a focused run. |
| Frontend lint | `npm run lint` | Completed without lint errors; existing warnings remained. |
| Frontend build | `npm run build` | Completed successfully; the build reported a bundle-size warning above 500 kB. |
| Browser end-to-end test | `npm run test:e2e` | 1 of 1 Playwright test passed on Chromium for the principal learner flow. |

The 61-test SQLite run and the 36-test PostgreSQL run are separate recorded runs. The focused Analytics and practice test runs have their own scopes and must not be added to the 61-test total.

## 3. End-to-end learner flow

The Playwright test in `frontend/e2e/learner-study-flow.spec.js` covers:

1. Logging in as a learner.
2. Finding a published course.
3. Enrolling in the course.
4. Opening a lesson and completing it.
5. Opening a quiz.
6. Selecting an answer and submitting the quiz.
7. Seeing the resulting score.

The test passed 1 of 1 on Chromium in a recorded run. It covers one principal learner journey and does not represent every role, browser, or system function.

## 4. Learning Analytics and Early Warning evaluation

### 4.1 Method

Learning Analytics uses an interpretable rule-based classification instead of a trained machine-learning model. The current implementation combines indicators for:

- Course completion pace
- Inactivity
- Consecutive low quiz scores
- Practice retention

The simulated cohort contains 24 learner personas. The evaluation compares the proposed rule-based classifier with a simpler baseline classifier on the same labeled synthetic cohort.

### 4.2 Recorded synthetic evaluation

In a recorded run:

- The baseline classifier achieved F1 = 0.737.
- The proposed classifier achieved F1 = 0.917.
- The synthetic cohort contained 24 learners.
- The proposed classifier identified 12 simulated at-risk learners.

These figures describe the behavior of the current rule set on the synthetic dataset. They do not prove predictive accuracy for real learners.

### 4.3 Interpretation and limits

- The cohort is simulated and does not represent a real student population.
- The labels and persona patterns are designed for demonstration and evaluation.
- Precision, recall, and F1 should be interpreted only for the tested synthetic cohort.
- The current system does not train or validate a model on real learner data.
- The dashboard is intended to provide explainable warning signals for instructors, not a definitive diagnosis of learner failure.

## 5. Short-practice component evaluation

The short-practice component includes:

- Short quizzes
- Vocabulary typing/recognition practice
- Character-writing activities

Recorded focused tests cover activity creation, authorization, repeated attempts, quiz and vocabulary scoring, and stroke storage.

The writing activity stores normalized stroke coordinates. It does not automatically recognize handwriting, validate stroke order, or grade the shape of a character. Quiz and vocabulary scores are automatic feedback for practice, not official course grades.

## 6. Security and quality limits

Automated tests cover selected access-control and validation rules, including:

- Role restrictions
- Course ownership
- Rejection of invalid grades
- Prevention of an administrator locking their own account

These tests are not a penetration test or a comprehensive security audit.

The current evidence does not include a quantitative load or performance benchmark. Manual checks for mobile layouts, complete keyboard-only interaction, selected network-error states, and browser-console errors remain incomplete. Therefore, the project should not claim comprehensive performance, accessibility, or reliability validation.

## 7. Representative defects and resolutions

| Issue | Root cause | Resolution |
|---|---|---|
| Warning reason appeared while risk status remained normal | A low-completion rule produced an explanation without raising the status to the corresponding warning level. | Adjusted the rule so a reported reason is reflected in the status. |
| Lesson completion timestamp changed after content editing | Completion time was inferred from the general update timestamp. | Added a separate `completed_at` timestamp recorded when the lesson becomes complete. |
