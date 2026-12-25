// StrykerJS mutation-testing config (dev tooling, not installed by `npm ci`).
// Install without touching package.json:
//   npm install --no-save @stryker-mutator/core @stryker-mutator/vitest-runner
// Run:  npx stryker run            (or pass --mutate to pick files, see docs/quality/MUTATION_TESTING.md)
export default {
  testRunner: "vitest",
  plugins: ["@stryker-mutator/vitest-runner"],
  mutate: ["src/insights.js", "src/api.js"],
  reporters: ["clear-text", "json"],
  jsonReporter: { fileName: "reports/mutation/mutation.json" },
  coverageAnalysis: "perTest",
  concurrency: 4,
  timeoutMS: 30000,
  tempDirName: ".stryker-tmp",
  cleanTempDir: true,
};
