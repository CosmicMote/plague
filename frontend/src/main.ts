import { mount } from "svelte";
import App from "./App.svelte";
import "./app.css";
import "uplot/dist/uPlot.min.css";

const app = mount(App, { target: document.getElementById("app")! });

export default app;
