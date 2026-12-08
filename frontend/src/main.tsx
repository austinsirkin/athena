import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import "@fontsource/poppins/latin-400.css";
import "@fontsource/poppins/latin-500.css";
import "@fontsource/poppins/latin-600.css";
import "./theme/tokens.css";
import "./theme/app.css";

import App from "./App";
import { apiModeFrom, createApi } from "./api/createApi";

const container = document.getElementById("root");
if (!container) throw new Error("Root element #root not found");

const mode = apiModeFrom(import.meta.env.VITE_ATHENA_API);
createApi(mode).then(
  (api) =>
    createRoot(container).render(
      <StrictMode>
        <App api={api} />
      </StrictMode>,
    ),
  () => {
    container.textContent = "Athena could not start. Please reload the page.";
  },
);
