const convertToLocalTime = (timestamp) => {
  return new Date(timestamp).toLocaleString();
};


export { convertToLocalTime };