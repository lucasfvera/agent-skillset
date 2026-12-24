# Testing review rules (`testing`)

Apply when the diff touches unit, component, or integration tests (`*.test.*`, `*.spec.*`, `*_test.go`), test fixtures, spies/mocks, or suite harnesses. On `*_test.go`, defer Go-specific testing idioms (stdlib `testing`, `cmp`, subtests, helpers, `MixedCaps` constants) to [`go.md`](go.md).

## 1. Strict issues (`[issue]`)

Check these first. Every violation produces flaky tests, parallel worker collisions, un-typechecked spies, or false-positive specs that pass while production is broken.

- **[no-settimeout-sleeps]** Await the returned promise, event helper, or explicit stability signal directly in unit tests; never pause with non-zero `setTimeout` timer sleeps (explicit `setTimeout(r, 0)` macrotask flushes are allowed).
- **[test-contract-types]** Type test fixtures and mock payloads with the producing service's real contract types rather than loose object shapes so contract drift fails at compile time.
- **[type-parameterized-test-spies]** Parameterize spy declarations with the target method signature (`jasmine.Spy<typeof svc.method>`) rather than bare `jasmine.Spy` so resolved values and call assertions stay type-checked.
- **[test-form-submit-via-dom-events]** Trigger form submissions in unit tests by dispatching a `submit` event on `<form>` or clicking an enabled submit button rather than invoking private or protected handler methods via bracket notation.
- **[assert-activated-route-component]** Assert the activated route component on the router state snapshot in navigation tests rather than checking only navigation success and URL path.
- **[assert-view-state-not-unused-router]** When a component switches views via internal state rather than router navigation, assert that the target child view is rendered or absent in the DOM instead of spying on an unused `router.navigate`.
- **[assert-variant-distinguishing-elements]** When testing a component variant that hides elements, assert both that the host renders and that elements unique to the default and sibling variants are absent so a broken fallback fails the test.
- **[integration-tests-match-production]** Drive integration tests through the shared suite factory and generated client the way production calls the API, rather than calling handlers directly, booting a parallel harness, or wrapping the client in test-only promises.
- **[shared-test-config-ports]** Register a distinct integration listen port per suite in the shared test config map rather than hardcoding ports in specs or sharing one port across parallel workers.
- **[test-unit-owned-contract]** Assert the contract owned by the unit under test (methods called, arguments, HTTP projection, status codes) rather than re-asserting payload fields a mock was hardcoded to return.
- **[no-self-asserting-constants]** Assert output produced by the code under test, never a hardcoded constant, alias, or local reassignment compared against itself.
- **[no-unproven-indirect-assertions]** Verify leak or security guarantees directly on the output, or confirm that injecting the leak causes an indirect spy assertion to fail.
- **[test-live-export-not-leftover]** Import and test the live exported component or module used by production; remove specs that only exercise an unused leftover duplicate.
- **[test-canonical-urls]** Assert canonical production URLs in tests rather than legacy or alternate paths that only pass through redirects.
- **[canned-fakes]** Return fixed, canned values from fakes and mocks; a fake that recomputes production logic agrees with the bug it should expose.
- **[test-unauthenticated-when-middleware-allows]** Keep unauthenticated-path tests when the route's middleware does not reject missing sessions rather than assuming every endpoint is auth-gated identically.

## 2. Style & conventions (`[style]`)

Check these after Pass 1. Align the spec to these patterns without crowding out `[issue]` findings.

- **[accessible-query-priority]** Query elements from most to least accessible (`getByRole` with name first, `getByTestId` last).
- **[no-locator-type-assertions]** Use the element type provided by the query locator or matcher directly without redundant `as` casts.
- **[test-user-event]** Drive user interactions with `user-event`, using `fireEvent` only when `user-event` cannot simulate the event.
- **[separate-queries-from-assertions]** Assign `screen.getBy...` results to variables before passing them into `expect(...)` calls.
- **[test-aaa-pattern]** Structure unit tests into clear Arrange, Act, and Assert phases with setup variables kept separate from execution and expectations.
- **[damp-tests]** Write [DAMP](https://abseil.io/resources/swe-book/html/ch12.html#tests_and_code_sharing_dampcomma_not_dr) tests: every `expect` call sits in the test body, so each test reads on its own, and shared helpers cover setup, act, and lookup only ([reuse-shared-test-mocks]). The `expect` may take named constants. When reuse and clarity pull apart in a test, clarity wins.
- **[behavior-not-implementation]** Assert user-visible behavior and public contract outputs rather than internal implementation details.
- **[test-adds-real-value]** Keep tests that pass the two-edit independent-oracle test: breaking the real production behavior fails the test against an independent oracle (not a copy of the code or constant under test) while refactoring internals keeps it green—covering observable runtime behavior, branching, error handling, accessibility, and live contract or safety boundaries (such as a route staying blocked when a flag is off). When a test fails that bar, check for a coverage gap first: if an underlying runtime behavior or exported function/API contract has no test that directly imports and exercises it (including a weak `typeof`, `toBeDefined()`, or export-existence check on an exported function—indirect coverage through a caller does not verify its public export or direct contract), **flag to strengthen** (rewrite or add a direct behavioral test rather than deleting coverage); **flag for deletion** (a single case, or the whole file only when every case qualifies) only when the test merely mirrors a static declaration already enforced by the compiler or literal inspection (constant, enum, or config key or literal, or type shape) or is completely subsumed by a stronger behavioral test in the same diff that directly imports and exercises the same exported symbol.
- **[test-new-branches-and-attributes]** Cover every state transition, error recovery path, partial-update field omission, and security or accessibility attribute (`alt`, `aria-label`, `target="_blank"`, `rel="noopener noreferrer"`) introduced in the diff with explicit unit assertions.
- **[assert-mock-presence-or-transformed-props]** When a child component is mocked, assert that the mock rendered or received a transformed prop from the real logic under test, not behavior defined inside the mock itself.
- **[no-css-class-assertions]** Verify visual states through accessible attributes or user-visible behavior in unit tests rather than asserting CSS class names or inline styles; drop the case if it is purely visual.
- **[test-realistic-fixtures]** Populate fixtures with production-like values (UUID v4 strings, real enum members, plausible amounts) rather than placeholders like `'tx-123'` or `'user-1'`.
- **[reuse-shared-test-mocks]** Reuse shared suite mocks, render helpers, and explicit typed no-op stubs (`test-typed-stubs`) instead of inventing one-off mock shapes, local provider wrappers, or `never`/`unknown` shortcuts.
- **[test-real-logger-off]** Use the real logger configured with `LogLevel.OFF` and spies when asserting log behavior rather than mocking the logger interface.
- **[no-non-contract-negative-tests]** Restrict negative assertions to hard contracts and regression fixes; omit assertions that removed paths, route constants, or unchosen product options are absent.
- **[no-overlapping-method-tests]** Scope each spec to the unit under review without re-testing behavior owned by another method or already covered in a sibling spec.
- **[test-names-describe-behavior]** Name tests for the enduring product behavior (not a feature flag, plan unit, or removed condition), extract repeated test strings into local `SCREAMING_SNAKE_CASE` constants in JS/TS (`MixedCaps` in Go), and place new integration specs in the same folder as sibling endpoint tests (`match-sibling-test-location`).
