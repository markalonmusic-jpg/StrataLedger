/* The 3.1-B start page: sign in, then list the companies this person may open. 3.1-C replaces it with the
   session screens (first-run, sign in, the launcher). It calls only registered 3.1 actions. */
(function () {
  "use strict";

  var form = document.getElementById("signin-form");
  var signinError = document.getElementById("signin-error");
  var companiesError = document.getElementById("companies-error");

  /* The contract's message, with the reference support looks up when something went wrong on the app's side. */
  function shown(error) {
    var withRef = (error.kind === "unavailable" || error.kind === "save_failed") && error.ref;
    return withRef ? error.message + " Reference: " + error.ref + "." : error.message;
  }

  function showCompanies(person) {
    document.getElementById("signin").hidden = true;
    document.getElementById("companies").hidden = false;
    document.getElementById("welcome").textContent = "Signed in as " + person.first_name + ".";
    return api.call("company.list", {}).then(function (data) {
      var list = document.getElementById("company-list");
      list.textContent = "";
      data.companies.forEach(function (company) {
        var item = document.createElement("li");
        item.textContent = company.company_code + " · " + company.legal_name;
        list.appendChild(item);
      });
      document.body.setAttribute("data-companies-loaded", String(data.companies.length));
    }, function (error) {
      companiesError.textContent = shown(error);
    });
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    signinError.textContent = "";
    var params = {
      username: document.getElementById("username").value,
      password: document.getElementById("password").value
    };
    api.call("session.signin", params).then(function (person) {
      document.getElementById("password").value = "";
      return showCompanies(person);
    }, function (error) {
      signinError.textContent = shown(error);
    });
  });

  api.call("session.capabilities", { page: "index.html" }).then(function () {
    document.body.setAttribute("data-ready", "1");
  }, function (error) {
    signinError.textContent = shown(error);
  });
})();
