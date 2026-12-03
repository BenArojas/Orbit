import { useNavigate } from "react-router-dom";
import { Command, CommandEmpty, CommandInput, CommandItem, CommandList } from "@ui-sdk/react/command";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle } from "@ui-sdk/react/dialog";
import { useSettingsStore } from "@/store/settings";

export function CommandPalette({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const navigate = useNavigate();
  const { themeMode, setThemeMode } = useSettingsStore();
  return <Dialog open={open} onOpenChange={onOpenChange}>
    <DialogContent className="foundation-palette" data-agent-hidden="" initialFocus="#orbit-command-search">
      <div className="palette-title"><DialogTitle>Go somewhere</DialogTitle><DialogClose aria-label="Close commands">Esc</DialogClose></div>
      <DialogDescription>Navigate Orbit or change its appearance.</DialogDescription>
      <Command onAction={(value) => {
        if (value === "theme") setThemeMode(themeMode === "light" ? "dark" : "light");
        else navigate(`/${value}`);
        onOpenChange(false);
      }}>
        <CommandInput id="orbit-command-search" aria-label="Find a command" placeholder="Search screens and appearance…" />
        <CommandEmpty>No matching commands.</CommandEmpty>
        <CommandList>
          {["Ideas", "Plans", "Live", "Review", "Settings", "Guide"].map((name) => <CommandItem key={name} value={name.toLowerCase()}>{name}</CommandItem>)}
          <CommandItem value="theme">Toggle theme</CommandItem>
        </CommandList>
      </Command>
    </DialogContent>
  </Dialog>;
}
