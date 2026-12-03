# Demonstration guide

Follow the [local startup instructions](../README.md). Set `WORKFLOW_MODE=mock` for this walkthrough. Verify that the control center shows **Salesforce Mock** and that the sidebar integration shows **Connected**.

1. Emit **Summer Offer** in the simulator. Watch the orchestrator delegate context and browser work. Compare the Chromium and WebKit records in the evidence explorer.
2. Read the evidence-linked report and review a proposed Jira action. Approving it creates a simulation receipt in the approval history.
3. Emit **Growth Summit** to observe the HTTP 500 registration failure.
4. Emit **Partner Series** to demonstrate a journey where the browser tests pass.

The Summer Offer fixture injects a controlled error based on the iPhone WebKit user agent. It is a deliberately created functional test fixture. WebKit emulation represents the affected profile in the demo. Synthetic abandonment figures describe a marketing observation. The reproduced browser behavior is evidence of a technical problem in the tested journey.

Open the investigation’s **Recordings** tab to play or download each clip. You can also find the clips in **Evidence** under **Video recording**. Each clip shows one Playwright test and appears when that browser context closes. Match the test ID to the screenshot, assertion, and network evidence.

If the simulator is disabled, configure the OpenAI API key and restart the API. If browser launch fails, install Chromium and WebKit into the same environment used by the API. If Salesforce is unavailable, check that the mock service is running and that the webhook destination and secret match. If the demonstration environment has no model credentials, run the automated end-to-end tests to verify the HTTP and browser paths with the test adapter.
