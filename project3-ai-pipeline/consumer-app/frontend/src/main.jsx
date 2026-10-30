import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource/ibm-plex-mono/400.css";
import "@fontsource/ibm-plex-mono/700.css";
import "./styles.css";
import AIConsumerConsole from "./App.jsx";

createRoot(document.getElementById("root")).render(
  <StrictMode>
    <AIConsumerConsole />
  </StrictMode>,
);
