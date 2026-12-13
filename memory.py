import string

def data(filename):
    with open(filename) as f:
        dataList = []
        for line in f:
            dataList.append(line.strip('\n'))

        return dataList

def node(line):
    line = line.lower()
    words = []
    for word in line.split(' '):
        word = word.strip(string.punctuation)
        if(not word.isalnum()):
            print ("1")
            for symbol in string.punctuation:
                if (symbol in word):
                    word = word.replace(symbol, ' ')

            words += word.split()
            
        else: words.append(word)

    return words

def main():
    dataset = data("notes.txt")
    print ("Added {0} lines\n".format(len(dataset)))
    nodeList = []
    for line in dataset:
        nodeList.append(node(line))

    print (nodeList)

main()
