// Sends the site's other names to iceblood.org, with path and query.
export default {
  fetch(request) {
    const { pathname, search } = new URL(request.url)
    return Response.redirect(`https://iceblood.org${pathname}${search}`, 301)
  }
}
