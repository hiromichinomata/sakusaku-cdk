// Emulator に deploy して確かめる統合テスト（npm run test:integ）
module.exports = {
  testEnvironment: 'node',
  roots: ['<rootDir>/integ'],
  testMatch: ['**/*.integ.ts'],
  transform: {
    '^.+\\.tsx?$': ['@swc/jest']
  },
  globalSetup: '<rootDir>/integ/global-setup.ts',
  testTimeout: 60_000,
};
