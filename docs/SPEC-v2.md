# EA&FS v2 — spec summary

Full spec (editable): https://claude.ai/artifact/1CA2xFdvWJnJdv8yz8Kvnw
Screen designs: https://claude.ai/artifact/9HNLUXvK4HQexQUEiwwCbR
Requirement baseline: AFS client review deck v1.0, 24 Oct 2026 (36 slides).

## Targets

| App | Users | Platforms |
| --- | --- | --- |
| Employee app | Employees | Android, iPhone |
| Admin app | Manager, Location HR/Admin | Web, Windows, Android |

## Modules

1–13 from the V1 plan: dashboard, branches, HR/Admin accounts, new joining (Draft/Complete, permanent Employee ID, ID card), employees, attendance (selfie + GPS punch, calendar, manual), shifts, corrections and leave, service reports, salary (Manager only, Paid locks), branch transfers, notifications and announcements, reports and settings.

14–17 new (26 Nov 2026, need client sign-off): employee journey timeline, document vault, relieving with automatic relieving letter + experience certificate, public QR verification page.

## Automatic PDFs

| Event | Document | Number format |
| --- | --- | --- |
| Joining completed | Joining confirmation letter, ID card | EAF-JL-YYYY-NNNN |
| Transfer effective | Transfer letter | EAF-TL-YYYY-NNNN |
| Salary marked Paid | Payslip | EAF-PS-YYYY-MM-NNNN |
| Service report submitted | Service report — engineer name, ID, branch printed inside the page | SR-YYYY-MM-NNNN |
| Relieving confirmed | Relieving letter, experience certificate | EAF-RL / EAF-EL-YYYY-NNNN |

File names use the document number only. Personal names appear inside the page, never in the file name.

## Phases

0. Audit and handoff (week 1)
1. Backend v2 and automatic PDFs (weeks 2–4)
2. Shared core and employee app (weeks 4–8)
3. Admin app on web, Windows, Android (weeks 6–11)
4. Pilot, store release, handover (weeks 11–13)
