/** Runs before the first paint: whoever comes to work, not to read, does not see the page flash by. */
export const beforePaint = `try{if(localStorage.getItem("works-here")||matchMedia("(display-mode: standalone)").matches||navigator.standalone)document.documentElement.dataset.entering=""}catch(e){}`;
