// Window may dispatch popstate in registration order even for capture listeners.
// Register before the Next router so a cancelled traversal cannot unmount the editor.
window.addEventListener("popstate", (event) => {
  if (!window.dispatchEvent(new Event("lockoffer:before-traverse", { cancelable: true }))) {
    event.stopImmediatePropagation();
  }
}, true);
