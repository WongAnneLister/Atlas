# Judge calibration

- Audit fingerprint: `e3c38d85675c37648cc43aeede749dc45ff5667a6711ec874d2ca3a59e0512c4`
- Source run SHA: `350916c0d7bf9b0e564b9854dbea3b8a133bd923`
- Source run config hash: `5149f2acda825d3bf5a82f9254a93b9b17662787a27a3c2717ae6b6c5a520761`
- Source run models: `{"fast": "deepseek-flash", "main": "deepseek-flash"}`
- Dataset versions: `{"bitext": "bitext/Bitext-customer-support-llm-chatbot-training-dataset@430d1a89bd93bd1fa23c16f29dd53e73f0087443", "flipkart_faqs": "NebulaByte/E-Commerce_FAQs@66a7c3105e6001ce7a314f113597b27a7b2e6228", "maktek_faqs": "MakTek/Customer_support_faqs_dataset@858a539411eaeb97cc2c78e3262d067abe8fa240", "philips_manuals": "InfiniFlow/Ecommerce-Customer-Service-Workflow@563e41c016e3d27a4501785e76cc0f3e6fd3fc84"}`
- Source eval file hash: `fe82c904801b17c7ba8162f01f4d8807c9ee7a3fba3c8c01f341429e17202cf9`
- Split: `test`
- Source run date: `2026-11-29T10:05:03.974779+00:00`
- Seed: `17`
- Bootstrap resamples: `2000`
- Audited rows with human labels: 0
- Judge status: kappa: n/a (0/30 labels)

30 more human labels are needed to reach 30.

The review sample includes every judge flag and a seeded sample of audited unflagged answers. Skipped rows are excluded. Estimates describe the labelled sample. Oversampling flags can shift recall and kappa relative to the full audit set.
Bootstrap intervals use the labelled rows. Kappa intervals omit draws with undefined agreement.
