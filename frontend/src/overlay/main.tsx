import { render } from "preact";
import "../styles/overlay.css";
import { OverlayApp } from "./OverlayApp";

const root = document.getElementById("overlay-root");
if (root) {
  render(<OverlayApp />, root);
}
