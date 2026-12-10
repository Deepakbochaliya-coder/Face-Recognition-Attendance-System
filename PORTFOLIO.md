# FaceTrack AI portfolio material

## GitHub repository description

A local-first Flask attendance dashboard with consent-based OpenCV LBPH face recognition, manual check-ins, SQLite reporting and an isolated read-only demo.

## CV bullets

- Built a full-stack attendance system with Flask, SQLite and OpenCV LBPH, combining browser-camera enrollment, threshold-based matching and manual check-ins.
- Implemented consent withdrawal, local biometric storage and transactional daily attendance recording with a database constraint that prevents duplicate check-ins.
- Developed a responsive Chart.js dashboard with daily, weekly and monthly analytics, filtered CSV/Excel exports and a synthetic portfolio demo that runs independently of private data.

## Interview practice

1. **How does a webcam frame turn into an attendance record?** The browser captures a JPEG and posts it to Flask. OpenCV detects one face, resizes and normalizes the crop, and predicts a label. A match within the distance threshold leads to a check-in after the service verifies current consent.
2. **What is the difference between detection and recognition?** Detection locates a face in an image. Recognition compares that face with enrolled identities. A frame can pass detection and still produce an unknown result.
3. **How does LBPH represent a face?** Local binary patterns describe each pixel's surrounding texture. LBPH builds histograms of those patterns across regions of the face and compares the histograms with training examples.
4. **Why choose LBPH for this project?** It runs on a CPU, trains on small local datasets and is available in OpenCV's contrib package. Its sensitivity to capture conditions makes supervised use and evaluation important.
5. **Why normalize face crops?** Resizing gives the recognizer a consistent input shape. Grayscale conversion removes color variation, and histogram equalization helps with some lighting differences.
6. **What does the recognition threshold control?** It sets the largest accepted LBPH distance. A stricter threshold can reduce false accepts at the cost of rejecting more genuine attempts.
7. **How would you evaluate recognition accuracy?** Collect a consented validation set across sessions and lighting conditions. Include people outside the training roster. Report false accepts and false rejects across thresholds and keep validation images out of training.
8. **What prevents two simultaneous scans from recording the same person twice?** SQLite enforces a unique combination of student, class and date. The insert handles that specific conflict without replacing the original time.
9. **Why does attendance have its own table?** One student can attend on many dates. Storing each check-in as a separate row supports date filters, aggregation, corrections and a foreign key to the student.
10. **How is consent represented?** Each decision adds a dated entry to the consent table. The newest entry determines current permission, and enrollment and matching both check that permission.
11. **What happens after someone withdraws consent?** Their face crops are erased and the shared model is invalidated. Retraining uses only remaining consenting participants. The attendance history still supports manual recordkeeping.
12. **How do you prevent SQL injection?** Queries bind submitted data as parameters. Filter column names come from a fixed application mapping.
13. **Why does a signed-in administrator still need a CSRF token?** Browsers can attach session cookies automatically. Requiring a token tied to the current session helps reject forged state-changing requests.
14. **How are passwords protected?** Werkzeug stores salted password hashes and verifies a supplied password against the hash. The administrator creates the initial password interactively.
15. **How do you calculate attendance percentage?** For today, divide present students by the total roster. For an individual, divide their check-in count by tracked days since registration. A teaching calendar would improve the handling of days with no check-ins.
16. **How does reporting work?** The API applies validated filter mappings to a joined SQLite query. Pandas formats the resulting rows as CSV or an Excel workbook. Formula-like values in user-controlled text receive a protective prefix.
17. **How does the public demo protect real records?** The application factory creates a separate temporary root, generates fictional data and rejects write requests. Camera access is disabled in demo mode.
18. **Why use a browser camera on a Mac?** The browser supplies explicit camera permissions and a live preview. With Flask bound to loopback, the frames travel only between the browser and the local server.
19. **What does the automated recognition test prove?** It verifies that real OpenCV LBPH training and prediction work on controlled synthetic textures, that a tight threshold rejects a dissimilar texture and that withdrawal invalidates the model. Human recognition accuracy needs a separate evaluation.
20. **What happens if a photograph fools the scanner?** The application has no liveness detector. An administrator can remove the false check-in and record the correct attendance manually. Evaluated anti-spoofing measures would be needed for a higher-assurance deployment.
