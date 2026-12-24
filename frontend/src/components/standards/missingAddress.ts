/** `/standards?show=missing`: the list of standards we do not hold stands open at the top of the Standards Library. */
export const MISSING_SEARCH = "?show=missing";
export const asksMissing = (search: string): boolean => new URLSearchParams(search).get("show") === "missing";
