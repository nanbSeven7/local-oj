/**
 * Local OJ entry — host half.
 *
 * The plugin is browser-only. This no-op host entry keeps a Loader row alive so
 * dsh-client-modules can discover the package's `dsh.client` declaration and
 * serve `lib/client.js` to the Web client.
 */
export function apply() {}
