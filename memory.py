import string

def data(filename):
    with open(filename) as f:
        dataList = []
        for line in f:
            dataList.append(line.strip('\n'))

        return dataList
    
class Node:
    def __init__(self, line):
        self.words = set()
        self.date_in = 0
        self.date_out = 0
        words = self.createWordSet(line)

    def createWordSet(self, line):
        for word in line.split(' '):
            word = word.lower()
            word = word.strip(string.punctuation)
            if(not word.isalnum()):
                for symbol in string.punctuation:
                    if (symbol in word):
                        word = word.replace(symbol, ' ')

                self.words.update(word.split())

            
            else: 
                self.words.add(word)

class NodeMemory:
    def __init__(self, data_list):
        self.word_dict = {}
        self.node_list = []
        self.dataToNodes(data_list)
        return

    def addNode(self, line):
        new_node = Node(line)
        for word in new_node.words:
            if (word in self.word_dict):
                self.word_dict[word] += 1
            else:
                self.word_dict[word] = 1
        return new_node

    # Use add node to add to node_list
    def dataToNodes(self, data_list):
        for line in data_list:
            # Create and add nodes to the nodelist
            self.node_list.append(self.addNode(line))

    #write to file

    #read from file

def main():
    dataset = data("notes.txt")
    print ("Added {0} lines\n".format(len(dataset)))

    print ("Creating Node Memory")
    nodeMemory = NodeMemory(dataset)

    #print(nodeMemory.node_list[-1].words)
    for node in nodeMemory.node_list:
        print (node.words)

    print ("\n")
    for word, count in nodeMemory.word_dict.items():
        print ("{0}: {1}".format(word,count))

main()
