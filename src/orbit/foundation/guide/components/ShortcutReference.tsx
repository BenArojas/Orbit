import type { GuideShortcut } from "@/types/guide";

export function ShortcutReference({ shortcuts }: { shortcuts: readonly GuideShortcut[] }) {
  return <section id="guide-shortcuts" className="foundation-card guide-shortcuts-card" aria-label="Keyboard shortcuts">
    <h2>Keyboard shortcuts</h2>
    <p>Shortcuts ignore typing inside inputs and untrusted synthetic events.</p>
    <div className="guide-shortcut-table-wrap">
      <table className="guide-shortcut-table">
        <thead>
          <tr>
            <th scope="col">Keys</th>
            <th scope="col">Action</th>
            <th scope="col">Where</th>
          </tr>
        </thead>
        <tbody>
          {shortcuts.map((shortcut) => (
            <tr key={`${shortcut.scope}-${shortcut.keys.join("-")}-${shortcut.action}`}>
              <td>
                <span className="guide-keys-group">
                  {shortcut.keys.map((key) => <kbd key={key}>{key}</kbd>)}
                </span>
              </td>
              <td>{shortcut.action}</td>
              <td className="guide-scope-cell">{shortcut.scope}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  </section>;
}
