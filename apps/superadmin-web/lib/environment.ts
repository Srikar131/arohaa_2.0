/** Reads the deployment environment. `APP_ENV` is the production signal (SC-117). */
export function appEnvironment(): string {
  const value = process.env.APP_ENV?.trim();
  return value ? value : "development";
}
