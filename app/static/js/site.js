document.documentElement.classList.add("js");

document.querySelectorAll("[data-password-toggle]").forEach((button) => {
  const input = document.getElementById(button.getAttribute("aria-controls"));
  if (!(input instanceof HTMLInputElement)) {
    return;
  }

  button.addEventListener("click", () => {
    const showPassword = input.type === "password";
    input.type = showPassword ? "text" : "password";
    button.textContent = showPassword ? "Hide" : "Show";
    button.setAttribute(
      "aria-label",
      showPassword ? "Hide password" : "Show password",
    );
  });
});

document.querySelectorAll("[data-character-counter]").forEach((field) => {
  const output = document.getElementById(
    field.getAttribute("data-character-counter"),
  );
  if (!output) {
    return;
  }

  const minimum = Number(field.getAttribute("minlength")) || 0;
  const maximum = Number(field.getAttribute("maxlength")) || 0;
  const updateCount = () => {
    const count = field.value.length;
    const countText = maximum
      ? `${count.toLocaleString()} of ${maximum.toLocaleString()} characters`
      : `${count.toLocaleString()} characters`;
    const minimumText = count < minimum
      ? `${(minimum - count).toLocaleString()} more to reach the minimum`
      : "minimum met";

    output.textContent = `${countText} - ${minimumText}`;
  };

  field.addEventListener("input", updateCount);
  updateCount();
});
