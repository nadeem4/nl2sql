import { request } from "./http.js";

export const listDatasources = () => request("GET", "/datasources");
