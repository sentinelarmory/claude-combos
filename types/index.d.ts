declare module 'claude-code' {
  interface PluginState {
    combos: { report: Shaped<string>; note: Shaped<string>; limits: Shaped<string>; expert: Shaped<boolean> }
  }
}
