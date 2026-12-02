// @ts-check

/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */

/**
 * The tokens of the user's own characters that they see on the table, in the store's order: the
 * targets of "Go to my token" on the character badge. Hidden and fogged tokens never count (a
 * player's store holds none of them; the GM's does).
 * @param {Iterable<TableObject>} objects
 * @param {number[]} characterIds  the user's own characters
 * @returns {TableObject[]}
 */
export function ownTokens(objects, characterIds) {
  const own = new Set(characterIds);
  return [...objects].filter(
    (object) => object.kind === "token" && own.has(object.data.character_id) && !object.data.hidden && !object.data.fogged,
  );
}

/**
 * The token to go to next: the one after `lastId`, from the start again after the last; the
 * first when `lastId` is none of them (the first click, or that token is gone).
 * @param {TableObject[]} tokens
 * @param {string | null} lastId
 * @returns {TableObject | null}
 */
export function nextToken(tokens, lastId) {
  if (!tokens.length) return null;
  const index = tokens.findIndex((token) => token.id === lastId);
  return tokens[(index + 1) % tokens.length];
}
