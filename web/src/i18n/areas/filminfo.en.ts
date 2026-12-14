import type { Translation } from "../types";
import type nl from "./filminfo.nl";

const en: Translation<typeof nl> = {
  aboutMovie: "About this movie",
  aboutShow: "About this show",
  trailer: "Watch trailer",
  directors: "Director",
  creators: "Created by",
  writers: "Writers",
  genres: "Genres",
  released: "Released",
  firstAired: "First aired",
  lastAired: "Last aired",
  runtime: "Runtime",
  minutes: "{n} min",
  seasons: "Seasons",
  seasonCount: "{n} seasons, {e} episodes",
  networks: "Network",
  studios: "Studio",
  countries: "Country",
  language: "Original language",
  status: "Status",
  budget: "Budget",
  revenue: "Revenue",
  rating: "Score",
  ratingValue: "{r}/10 ({n} votes)",
  imdb: "IMDb",
  cast: "Cast",
  source: "Info and photos: TMDB.",
};

export default en;
