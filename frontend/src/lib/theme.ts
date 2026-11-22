const THEME_KEY = "sc.theme";

/** Runs in <head> before paint so a saved dark theme never flashes light. */
export const THEME_INIT_SCRIPT = `try{var t=localStorage.getItem("${THEME_KEY}");if(t==="dark"||t==="light")document.documentElement.dataset.theme=t}catch(e){}`;

export function toggleTheme() {
	const root = document.documentElement;
	const next = root.dataset.theme === "dark" ? "light" : "dark";
	root.dataset.theme = next;
	try {
		localStorage.setItem(THEME_KEY, next);
	} catch {
		// Private mode: theme still applies for this page.
	}
}

export function readStored(key: string) {
	try {
		return localStorage.getItem(key);
	} catch {
		return null;
	}
}

export function writeStored(key: string, value: string) {
	try {
		localStorage.setItem(key, value);
	} catch {
		// Ignore: preference just won't persist.
	}
}
